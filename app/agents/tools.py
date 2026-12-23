"""聊天 Agent 本地数据库查询工具集（同时支持 LangChain ToolNode 与原生 JSON Schema 调用）。"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select

from app.db.models import AlertTask, CategoryAlias, DailyReport, StoreDaily, Watch, utc_now
from app.metrics.ad_review import compare_ad_periods
from app.metrics.calculator import (
    calculate_daily_metrics,
    calculate_finance_metrics,
    growth,
    known_sum,
    ratio,
)
from app.services.competitors import history_items

LOCAL_TOOLS = {
    "query_sku_list": "列出已导入的商品 SKU 和店铺，可用 keyword 模糊查找。",
    "query_sales": "查询本地经营表里的日销量和销售额，返回所选周期合计、日环比及热销 SKU。",
    "query_traffic": "查询本地经营表里的访客、订单和转化率。",
    "query_inventory": "读取本地经营表里每件商品最近一次库存记录及可售天数。",
    "query_alerts": "按日期范围与处理状态读取本地经营告警任务（转化、退款、库存、销量异常）。",
    "query_returns": "查询已导入的退款订单、退款率和商品真实评价摘要。",
    "query_profit": "按店铺、SKU、平台与周期确定性核算毛利、毛利率、净利、净利率，缺失成本字段时不估算并提示缺失项。",
    "query_finance": "按店铺、SKU、平台与周期核算财务及推广费占总销售额比例。compare_ads=true 可对比两期推广费占比与总订单，无广告归因数据。",
    "query_competitor_watches": "查询当前关注的外部市场商品及其最近快照变动记录。",
}

CATEGORY_ALIAS_TOOLS = {
    "confirm_category_alias": (
        "将用户确认过的口语词或简称与平台标准类目字段和原值固化写入本地同义词映射表，"
        "后续查询同一口语词时可 0 积分直接命中。"
    ),
}


def tool_schema(name: str) -> dict[str, Any]:
    if name == "confirm_category_alias":
        return {
            "type": "object",
            "properties": {
                "platform": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 32,
                    "description": "平台标识，如 tmall、jd、douyin、taobao",
                },
                "user_term": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 120,
                    "description": "用户使用的口语词或简称，如 游戏主机、PS5",
                },
                "field": {
                    "type": "string",
                    "enum": ["category_l1", "category_l2", "category_l3", "category_name"],
                    "description": "平台标准类目字段层级",
                },
                "canonical_value": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 200,
                    "description": "平台标准类目原值",
                },
            },
            "required": ["platform", "user_term", "field", "canonical_value"],
            "additionalProperties": False,
        }
    if name == "query_competitor_watches":
        return {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "maxLength": 100},
                "product_type": {"type": "string", "maxLength": 120},
            },
            "additionalProperties": False,
        }
    if name in {"query_profit", "query_finance"}:
        extra = {
            "start_date": {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$",
                           "description": "指定历史区间的首日，须同时传 end_date，不能传 days。"},
            "end_date": {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$",
                         "description": "含当日，区间最多365天。两期复盘总天数须为偶数。"},
            "compare_ads": {
                "type": "boolean",
                "description": "仅做两期复盘时启用。最近两期传总天数 days，历史两期仅传起止日期。限定同店同SKU同平台。",
            },
        } if name == "query_finance" else {}
        return {
            "type": "object",
            "properties": {
                **extra,
                "store": {"type": "string", "maxLength": 100},
                "sku": {"type": "string", "maxLength": 100},
                "days": {"type": "integer", "minimum": 1, "maximum": 365},
                "platform": {
                    "type": "string",
                    "maxLength": 32,
                    "description": "平台标识，如 taobao、tmall、jd、pdd、douyin",
                },
            },
            "additionalProperties": False,
        }
    properties: dict[str, Any] = {"store": {"type": "string", "maxLength": 100}}
    if name == "query_sku_list":
        properties["keyword"] = {"type": "string", "maxLength": 100}
    else:
        properties.update(
            sku={"type": "string", "maxLength": 100},
            days={"type": "integer", "minimum": 1, "maximum": 90},
        )
        if name == "query_alerts":
            properties["status"] = {
                "type": "string",
                "enum": ["", "pending", "processing", "done", "reviewed", "ignored"],
            }
    return {"type": "object", "properties": properties, "additionalProperties": False}


def finance_window(days=None, start_date=None, end_date=None, compare_ads=False):
    """Return duration and optional inclusive bounds before approval or data access."""
    bounds = None
    if start_date is not None or end_date is not None:
        if days is not None or not all(isinstance(v, str) for v in (start_date, end_date)):
            raise ValueError("历史查询须同时提供 start_date 和 end_date，不能混用 days。")
        try:
            start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
            if (start.isoformat(), end.isoformat()) != (start_date, end_date):
                raise ValueError
        except ValueError:
            raise ValueError("请使用有效的 YYYY-MM-DD 日期。") from None
        days = (end - start).days + 1
        bounds = start, end
    elif days is None:
        days = 30
    if type(days) is not int or not 1 <= days <= 365:
        raise ValueError("查询范围须为正序的 1 至 365 天。")
    if compare_ads and days % 2:
        raise ValueError("两期复盘的总天数须为偶数。")
    return days, bounds


class ChatTools:
    """本地经营与关注商品数据库查询工具集合。"""

    def __init__(self, sessions):
        self.sessions = sessions

    def query_sku_list(self, keyword: str = "", store: str = "") -> dict[str, Any]:
        query = (
            select(StoreDaily.store, StoreDaily.sku)
            .distinct()
            .order_by(StoreDaily.store, StoreDaily.sku)
        )
        if keyword:
            query = query.where(
                StoreDaily.sku.icontains(keyword, autoescape=True)
                | StoreDaily.store.icontains(keyword, autoescape=True)
            )
        if store:
            query = query.where(StoreDaily.store == store)
        with self.sessions() as db:
            rows = db.execute(query.limit(101)).all()
        return {
            "items": [{"store": row.store, "sku": row.sku} for row in rows[:100]],
            "truncated": len(rows) > 100,
        }

    def _get_rows(
        self, sku: str = "", days: int = 30, store: str = "", platform: str = "",
        bounds: tuple[date, date] | None = None,
    ):
        query = select(StoreDaily)
        if sku:
            query = query.where(func.lower(StoreDaily.sku) == sku.lower())
        if store:
            query = query.where(StoreDaily.store == store)
        norm_platform = str(platform or "").strip().lower()
        if norm_platform:
            query = query.where(func.lower(StoreDaily.platform) == norm_platform)
        with self.sessions() as db:
            if bounds:
                start, end = bounds
            else:
                if db.info.get("jd_simulation"):
                    from app.services.simulated_store import clock
                    end = db.scalar(select(clock.c.through))
                else:
                    end = db.scalar(query.with_only_columns(func.max(StoreDaily.day)))
                if end is None:
                    return {}, []
                start = end - timedelta(days=days - 1)
            rows = db.scalars(
                query.where(StoreDaily.day.between(start, end)).order_by(
                    StoreDaily.day, StoreDaily.id
                )
            ).all()
        scope: dict[str, Any] = {
            "start": start,
            "end": end,
            "sku": sku or None,
            "store": store or None,
        }
        if norm_platform:
            scope["platform"] = norm_platform
        return scope, rows

    def _comparison(self, scope, days, sku, store, columns):
        if not scope or not getattr(self.sessions, "kw", {}).get("info", {}).get("jd_simulation"):
            return {}
        from app.services.simulated_store import STORE, comparison
        if store and store != STORE:
            return {}
        with self.sessions() as db:
            report = comparison(db, scope["end"], days, sku, columns=columns)
        return {"comparison": report} if report else {}

    def query_sales(self, sku: str = "", days: int = 7, store: str = "") -> dict[str, Any]:
        scope, rows = self._get_rows(sku, days, store)
        extra = self._comparison(scope, days, sku, store, ("sales", "units"))
        by_day = defaultdict(list)
        by_sku = defaultdict(list)
        for row in rows:
            by_day[row.day].append(row)
            by_sku[row.store, row.sku].append(row)
        previous = None
        data = []
        for day, items in by_day.items():
            point: dict[str, Any] = {
                "day": day,
                "units": known_sum(items, "units"),
                "sales": known_sum(items, "sales"),
            }
            if previous and day - previous["day"] == timedelta(days=1):
                point["units_change"] = growth(point["units"], previous["units"])
                point["sales_change"] = growth(point["sales"], previous["sales"])
            data.append(point)
            previous = point
        products = [
            {
                "store": shop,
                "sku": product,
                "units": known_sum(series, "units"),
                "sales": known_sum(series, "sales"),
            }
            for (shop, product), series in by_sku.items()
        ]
        return {
            "scope": scope,
            **extra,
            "rows": data,
            "total_units": extra["comparison"].get("current", {}).get("units") if extra else known_sum(rows, "units"),
            "total_sales": extra["comparison"].get("current", {}).get("sales") if extra else known_sum(rows, "sales"),
            "top_skus": {
                metric: sorted(
                    (row for row in products if row[metric] is not None),
                    key=lambda row: row[metric],
                    reverse=True,
                )[:10]
                for metric in ("units", "sales")
            },
        }

    def query_traffic(self, sku: str = "", days: int = 7, store: str = "") -> dict[str, Any]:
        scope, rows = self._get_rows(sku, days, store)
        matched = [row for row in rows if row.orders is not None and row.visitors is not None]
        extra = self._comparison(scope, days, sku, store, ("orders", "visitors"))
        current = extra["comparison"]["current"] if extra else None
        return {
            "scope": scope,
            **extra,
            "visitors": current.get("visitors") if current else known_sum(rows, "visitors"),
            "orders": current.get("orders") if current else known_sum(rows, "orders"),
            "conversion": (ratio(current.get("orders"), current.get("visitors")) if current else
                           ratio(known_sum(matched, "orders"), known_sum(matched, "visitors"))),
            "comparable_records": len(matched),
        }

    def query_inventory(self, sku: str = "", days: int = 7, store: str = "") -> dict[str, Any]:
        scope, rows = self._get_rows(sku, days, store)
        by_product = defaultdict(list)
        for row in rows:
            by_product[row.store, row.sku].append(row)
        latest = []
        for series in by_product.values():
            snapshot = next((row for row in reversed(series) if row.stock is not None), None)
            if snapshot is None:
                continue
            _, metrics = calculate_daily_metrics(
                snapshot.day, [row for row in series if row.day <= snapshot.day]
            )
            latest.append(
                {
                    "store": snapshot.store,
                    "sku": snapshot.sku,
                    "stock": snapshot.stock,
                    "day": snapshot.day,
                    "stock_days": metrics[0]["stock_days"],
                }
            )
        return {"scope": scope, "items": latest[:100], "truncated": len(latest) > 100}

    def query_returns(self, sku: str = "", days: int = 7, store: str = "") -> dict[str, Any]:
        scope, rows = self._get_rows(sku, days, store)
        matched = [row for row in rows if row.refunds is not None and row.orders is not None]
        return {
            "scope": scope,
            "refunds": known_sum(rows, "refunds"),
            "refund_rate": ratio(known_sum(matched, "refunds"), known_sum(matched, "orders")),
            "reviews": [
                {"day": row.day, "store": row.store, "sku": row.sku, "note": row.review}
                for row in reversed(rows)
                if row.review
            ][:20],
        }

    def _build_finance_report(
        self,
        store: str = "",
        sku: str = "",
        days: int = 30,
        platform: str = "",
        compare_ads: bool = False,
        bounds: tuple[date, date] | None = None,
    ) -> dict[str, Any]:
        norm_platform = str(platform or "").strip().lower()
        raw_scope, rows = self._get_rows(
            sku=sku, days=days, store=store, platform=norm_platform, bounds=bounds
        )
        overall = calculate_finance_metrics(rows)

        by_day = defaultdict(list)
        by_platform = defaultdict(list)
        for row in rows:
            by_day[row.day].append(row)
            plat_key = (row.platform or "unknown").strip().lower() or "unknown"
            by_platform[plat_key].append(row)

        daily_items = []
        for day_key in sorted(by_day.keys()):
            day_metrics = calculate_finance_metrics(by_day[day_key])
            daily_items.append(
                {
                    "day": day_key.isoformat(),
                    "row_count": day_metrics["row_count"],
                    "sales": day_metrics["sales"],
                    "product_cost": day_metrics["product_cost"],
                    "ad_spend": day_metrics["ad_spend"],
                    "platform_fee": day_metrics["platform_fee"],
                    "logistics_fee": day_metrics["logistics_fee"],
                    "refund_amount": day_metrics["refund_amount"],
                    "gross_profit": day_metrics["gross_profit"],
                    "gross_margin": day_metrics["gross_margin"],
                    "net_profit": day_metrics["net_profit"],
                    "net_margin": day_metrics["net_margin"],
                    "ad_roi": day_metrics["ad_roi"],
                    "breakeven_roi": day_metrics["breakeven_roi"],
                    "loss_making_ad_warning": day_metrics["loss_making_ad_warning"],
                    "ad_roi_status": day_metrics["ad_roi_status"],
                    "acos": day_metrics["acos"],
                    "spend_share": day_metrics["acos"],
                    "refund_rate": day_metrics["refund_rate"],
                    "missing_fields": day_metrics["missing_fields"],
                    "is_complete": day_metrics["is_complete"],
                }
            )

        platform_items = []
        for plat_key in sorted(by_platform.keys()):
            plat_metrics = calculate_finance_metrics(by_platform[plat_key])
            platform_items.append(
                {
                    "platform": plat_key,
                    "row_count": plat_metrics["row_count"],
                    "sales": plat_metrics["sales"],
                    "product_cost": plat_metrics["product_cost"],
                    "ad_spend": plat_metrics["ad_spend"],
                    "platform_fee": plat_metrics["platform_fee"],
                    "logistics_fee": plat_metrics["logistics_fee"],
                    "refund_amount": plat_metrics["refund_amount"],
                    "gross_profit": plat_metrics["gross_profit"],
                    "gross_margin": plat_metrics["gross_margin"],
                    "net_profit": plat_metrics["net_profit"],
                    "net_margin": plat_metrics["net_margin"],
                    "ad_roi": plat_metrics["ad_roi"],
                    "breakeven_roi": plat_metrics["breakeven_roi"],
                    "loss_making_ad_warning": plat_metrics["loss_making_ad_warning"],
                    "ad_roi_status": plat_metrics["ad_roi_status"],
                    "acos": plat_metrics["acos"],
                    "spend_share": plat_metrics["acos"],
                    "refund_rate": plat_metrics["refund_rate"],
                    "missing_fields": plat_metrics["missing_fields"],
                    "missing_row_counts": plat_metrics["missing_row_counts"],
                    "is_complete": plat_metrics["is_complete"],
                }
            )

        scope: dict[str, Any] = {
            "start": raw_scope.get("start"),
            "end": raw_scope.get("end"),
            "store": store or None,
            "sku": sku or None,
            "days": days,
            "sample_days": len(by_day),
            "latest_data_date": max(by_day, default=None),
            "missing_days": [
                day.isoformat() for i in range(days)
                if (day := raw_scope["start"] + timedelta(days=i)) not in by_day
            ] if raw_scope else [],
            "platform": norm_platform or None,
            "row_count": len(rows),
        }
        summary: dict[str, Any] = {
            "sales": overall["sales"],
            "product_cost": overall["product_cost"],
            "ad_spend": overall["ad_spend"],
            "platform_fee": overall["platform_fee"],
            "logistics_fee": overall["logistics_fee"],
            "refund_amount": overall["refund_amount"],
            "gross_profit": overall["gross_profit"],
            "gross_margin": overall["gross_margin"],
            "net_profit": overall["net_profit"],
            "net_margin": overall["net_margin"],
            "ad_roi": overall["ad_roi"],
            "breakeven_roi": overall["breakeven_roi"],
            "loss_making_ad_warning": overall["loss_making_ad_warning"],
            "ad_roi_status": overall["ad_roi_status"],
            "acos": overall["acos"],
            "spend_share": overall["acos"],
            "refund_rate": overall["refund_rate"],
            "formulas": overall["formulas"],
        }
        notice = (
            overall["missing_notice"]
            if overall["missing_notice"]
            else "参与核算的财务字段完整，指标均为确定性 Decimal 精确计算结果。"
        )
        if not rows:
            notice = "查询范围内无经营数据，不能将缺失视为零或改查其他日期。"
        elif scope["missing_days"]:
            notice = f"仅有 {len(by_day)}/{days} 天记录，汇总仅含已有数据。" + notice
        return {
            "scope": scope,
            "source": "store_daily",
            "exact_sku": bool(sku) and all(row.sku == sku for row in rows),
            "metric_basis": "本地 spend_share（旧键 acos）为推广费占总销售额比例，ad_roi 为总销售额/推广费。没有广告归因销售额，无法计算广告 ACOS 或 ROAS。",
            **({"ad_comparison": compare_ad_periods(rows, scope["start"], days)} if compare_ads else {}),
            "summary": summary,
            "missing_fields": overall["missing_fields"],
            "missing_row_counts": overall["missing_row_counts"],
            "is_complete": overall["is_complete"],
            "notice": notice if sku else notice + "这是汇总范围，不能据此判断某个商品缺数。",
            "anti_hallucination_rule": (
                "严禁将缺失的成本或费用字段按 0 估算或自行补全。按缺失清单说明缺项，"
                "零分母及无广告归因数据的情况应分别解释。"
            ),
            "daily": daily_items,
            "by_platform": platform_items,
        }

    def query_profit(
        self, store: str = "", sku: str = "", days: int = 30, platform: str = ""
    ) -> dict[str, Any]:
        return self._build_finance_report(
            store=store, sku=sku, days=days, platform=platform
        )

    def query_finance(
        self, store: str = "", sku: str = "", days: int | None = None, platform: str = "",
        compare_ads: bool = False, start_date: str | None = None, end_date: str | None = None,
    ) -> dict[str, Any]:
        days, bounds = finance_window(days, start_date, end_date, compare_ads)
        return self._build_finance_report(
            store=store, sku=sku, days=days, platform=platform, compare_ads=compare_ads, bounds=bounds
        )

    def query_alerts(
        self, sku: str = "", days: int = 7, store: str = "", status: str = ""
    ) -> dict[str, Any]:
        with self.sessions() as db:
            latest_task_day = db.scalar(select(func.max(AlertTask.date)))
            if latest_task_day is not None:
                start = latest_task_day - timedelta(days=days - 1)
                stmt = select(AlertTask).where(AlertTask.date.between(start, latest_task_day))
                if sku:
                    stmt = stmt.where(func.lower(AlertTask.sku) == sku.lower())
                if store:
                    stmt = stmt.where(AlertTask.store == store)
                if status:
                    stmt = stmt.where(AlertTask.status == status)
                task_rows = db.scalars(
                    stmt.order_by(AlertTask.date.desc(), AlertTask.severity.desc(), AlertTask.id)
                    .limit(101)
                ).all()
                items = [
                    {
                        "id": row.id,
                        "day": row.date,
                        "store": row.store,
                        "sku": row.sku,
                        "code": row.alert_type,
                        "severity": row.severity,
                        "reason": row.reason,
                        "status": row.status,
                        "agent_summary": (row.agent_result or {}).get("summary", ""),
                    }
                    for row in task_rows[:100]
                ]
                return {
                    "scope": {
                        "start": start,
                        "end": latest_task_day,
                        "store": store,
                        "sku": sku,
                        "status": status or "all",
                    },
                    "items": items,
                    "truncated": len(task_rows) > 100,
                }

            end = db.scalar(select(func.max(DailyReport.day)))
            if end is None:
                return {"items": [], "scope": {}}
            start = end - timedelta(days=days - 1)
            reports = db.scalars(
                select(DailyReport)
                .where(DailyReport.day.between(start, end))
                .order_by(DailyReport.day.desc())
            )
            items = [
                {**alert, "day": row.day}
                for row in reports
                for alert in (row.data or {}).get("alerts", [])
                if (not sku or alert["sku"].casefold() == sku.casefold())
                and (not store or alert["store"] == store)
                and (not status or alert.get("status", "pending") == status)
            ]
        return {
            "scope": {"start": start, "end": end, "store": store, "sku": sku},
            "items": items[:100],
            "truncated": len(items) > 100,
        }

    def query_competitor_watches(
        self, keyword: str = "", product_type: str = ""
    ) -> dict[str, Any]:
        with self.sessions() as db:
            stmt = select(Watch).order_by(Watch.id)
            if keyword:
                stmt = stmt.where(
                    Watch.name.icontains(keyword, autoescape=True)
                    | Watch.product_type.icontains(keyword, autoescape=True)
                )
            if product_type:
                stmt = stmt.where(Watch.product_type == product_type)
            watches = db.scalars(stmt.limit(30)).all()
            items = []
            for watch in watches:
                history = history_items(db, watch.id, limit=3)
                items.append(
                    {
                        "id": watch.id,
                        "name": watch.name,
                        "product_type": watch.product_type,
                        "platform": watch.platform,
                        "active": watch.active,
                        "recent_snapshots": [
                            {
                                "snapshot_id": h["id"],
                                "captured_at": h["captured_at"],
                                "fields": h["fields"],
                                "changes": h["changes"],
                            }
                            for h in history
                        ],
                    }
                )
        return {"items": items, "count": len(items)}

    def confirm_category_alias(
        self,
        platform: str,
        user_term: str,
        field: str,
        canonical_value: str,
    ) -> dict[str, Any]:
        norm_platform = str(platform or "").strip().lower()
        norm_term = str(user_term or "").strip().lower()
        norm_field = str(field or "").strip()
        norm_value = str(canonical_value or "").strip()
        if not (norm_platform and norm_term and norm_field and norm_value):
            raise ValueError("platform、user_term、field、canonical_value 均不能为空")

        with self.sessions() as db:
            existing = db.scalar(
                select(CategoryAlias).where(
                    CategoryAlias.platform == norm_platform,
                    CategoryAlias.user_term == norm_term,
                )
            )
            if existing is not None:
                existing.field = norm_field
                existing.canonical_value = norm_value
                existing.confirmed = True
                existing.updated_at = utc_now()
                alias = existing
                action = "updated"
            else:
                alias = CategoryAlias(
                    platform=norm_platform,
                    user_term=norm_term,
                    field=norm_field,
                    canonical_value=norm_value,
                    confirmed=True,
                )
                db.add(alias)
                action = "created"
            db.commit()
            db.refresh(alias)
            return {
                "status": "confirmed",
                "action": action,
                "alias": {
                    "id": alias.id,
                    "platform": alias.platform,
                    "user_term": alias.user_term,
                    "field": alias.field,
                    "canonical_value": alias.canonical_value,
                    "confirmed": alias.confirmed,
                },
            }


def create_chat_tools(chat_tools: ChatTools) -> list[Any]:
    """将 ChatTools 方法封装为 LangChain @tool 对象，供 LangGraph ToolNode 执行。"""
    try:
        from langchain_core.tools import tool
    except ModuleNotFoundError:
        return []

    def _json_str(data: Any) -> str:
        return json.dumps(data, ensure_ascii=False, default=str)

    @tool
    def query_sku_list(keyword: str = "", store: str = "") -> str:
        """列出本地已导入的商品 SKU 和店铺，可按 keyword 或 store 过滤。"""
        return _json_str(chat_tools.query_sku_list(keyword=keyword, store=store))

    @tool
    def query_sales(sku: str = "", days: int = 7, store: str = "") -> str:
        """查询本地经营表日销量、销售额、环比变化及热销 SKU。参数: sku, days(1-90), store。"""
        return _json_str(
            chat_tools.query_sales(sku=sku, days=max(1, min(90, days)), store=store)
        )

    @tool
    def query_traffic(sku: str = "", days: int = 7, store: str = "") -> str:
        """查询本地经营表访客数、成交订单数与转化率。参数: sku, days(1-90), store。"""
        return _json_str(
            chat_tools.query_traffic(sku=sku, days=max(1, min(90, days)), store=store)
        )

    @tool
    def query_inventory(sku: str = "", days: int = 7, store: str = "") -> str:
        """查询本地每件商品最近一次可售库存及可售天数。参数: sku, days(1-90), store。"""
        return _json_str(
            chat_tools.query_inventory(sku=sku, days=max(1, min(90, days)), store=store)
        )

    @tool
    def query_alerts(
        sku: str = "", days: int = 7, store: str = "", status: str = ""
    ) -> str:
        """查询本地经营异常告警任务。status 可选 pending/processing/done/reviewed/ignored。"""
        return _json_str(
            chat_tools.query_alerts(
                sku=sku, days=max(1, min(90, days)), store=store, status=status
            )
        )

    @tool
    def query_returns(sku: str = "", days: int = 7, store: str = "") -> str:
        """查询本地退款订单数、退款率及近期买家评价摘要。参数: sku, days(1-90), store。"""
        return _json_str(
            chat_tools.query_returns(sku=sku, days=max(1, min(90, days)), store=store)
        )

    @tool
    def query_profit(
        store: str = "", sku: str = "", days: int = 30, platform: str = ""
    ) -> str:
        """确定性核算本地经营数据的毛利、毛利率、净利、净利率，缺失成本字段时不估算并提示缺失项。参数: store, sku, days(1-365), platform。"""
        return _json_str(
            chat_tools.query_profit(
                store=store,
                sku=sku,
                days=max(1, min(365, days)),
                platform=platform,
            )
        )

    @tool
    def query_finance(
        store: str = "", sku: str = "", days: int | None = None, platform: str = "",
        compare_ads: bool = False, start_date: str | None = None, end_date: str | None = None,
    ) -> str:
        """查询财务。指定历史闭区间传 start_date 和 end_date (YYYY-MM-DD)，与最近 days 天互斥。最多365天。compare_ads=True 需同店同SKU同平台、总天数为偶数，无广告归因数据。"""
        return _json_str(
            chat_tools.query_finance(
                compare_ads=compare_ads,
                start_date=start_date,
                end_date=end_date,
                store=store,
                sku=sku,
                days=days,
                platform=platform,
            )
        )

    @tool
    def query_competitor_watches(keyword: str = "", product_type: str = "") -> str:
        """查询已添加关注的外部市场商品及最近采集快照的价格、促销、卖点变化。"""
        return _json_str(
            chat_tools.query_competitor_watches(keyword=keyword, product_type=product_type)
        )

    @tool
    def confirm_category_alias(
        platform: str, user_term: str, field: str, canonical_value: str
    ) -> str:
        """将用户确认过的口语词与平台标准类目映射固化写入本地同义词表。"""
        return _json_str(
            chat_tools.confirm_category_alias(
                platform=platform,
                user_term=user_term,
                field=field,
                canonical_value=canonical_value,
            )
        )

    return [
        query_sku_list,
        query_sales,
        query_traffic,
        query_inventory,
        query_alerts,
        query_returns,
        query_profit,
        query_finance,
        query_competitor_watches,
        confirm_category_alias,
    ]
