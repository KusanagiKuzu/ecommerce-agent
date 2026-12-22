"""广告计划只读工具。调用者负责验证店铺成员、报表开关与本次查询授权。"""
from datetime import date, timedelta
from decimal import Decimal

from pydantic_core import to_jsonable_python
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AdFact, Investigation, StoreDaily
from app.metrics.ad_attribution import (
    BUDGET_LIMIT, SAMPLE_RULE, cost_comparison, sample_warning, summarize_period,
)
from app.metrics.ad_review import compare_ad_periods
from app.routes.ad_reports import SCOPE_FIELDS
from app.services.tool_policy import digest


def _orders(db, case, start, end, today):
    scope = dict(store=case.store, platform=case.platform, sku=case.sku)
    rows = db.scalars(select(StoreDaily).filter_by(**scope).where(
        StoreDaily.day.between(start, min(end, today))
    ).order_by(StoreDaily.day)).all()
    result = compare_ad_periods(rows, start, (end - start).days + 1)
    if not rows:
        result["missing_days"] = [
            (start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)
        ]
    result.update(
        source="store_daily", scope=scope, basis="推广费 / 总销售额，订单为经营总订单",
        start=start, end=end, captured_day=today,
        sources=[dict(id=r.id, day=r.day, orders=r.orders, sales=r.sales, ad_spend=r.ad_spend)
                 for r in rows],
    )
    return to_jsonable_python(result)


def _attribution(db, case, start, end, today, pinned):
    bounds = [
        AdFact.store == case.store, AdFact.platform == case.platform,
        AdFact.level == "product", AdFact.object_id == case.sku,
        AdFact.day.between(start, min(end, today)),
    ]
    if pinned:
        bounds.extend(getattr(AdFact, key) == pinned[key] for key in SCOPE_FIELDS)
    fields = [getattr(AdFact, key) for key in SCOPE_FIELDS]
    scopes = db.execute(select(*fields).where(*bounds).distinct().order_by(*fields)).mappings().all()
    result = dict(source="ad_facts", captured_day=today.isoformat(), store=case.store,
                  platform=case.platform, sku=case.sku, start=start.isoformat(), end=end.isoformat())
    if not scopes:
        return {**result, "scope": pinned, "reason": "缺少匹配的商品级广告日报"}
    if len(scopes) > 1:
        # 只返回候选维度，不在用户选择前汇总任何候选的指标。
        return {**result, "reason": "有多个广告范围，请人工确认账户、站点、活动和归因口径",
                "candidates": [{"id": digest(dict(row)), "scope": dict(row)} for row in scopes]}
    scope = dict(scopes[0])
    latest = select(AdFact.key, func.max(AdFact.revision).label("rev")).filter_by(
        **scope
    ).where(*bounds).group_by(AdFact.key).subquery()
    rows = db.scalars(select(AdFact).join(
        latest, (AdFact.key == latest.c.key) & (AdFact.revision == latest.c.rev)
    ).where(*bounds)).all()
    by_day = {row.day.isoformat(): row for row in rows}

    def period(first, last):
        report = summarize_period(rows, first, last)
        for source in report["sources"]:
            row = by_day[source["day"]]
            source.update(spend=str(row.spend), attributed_sales=str(row.attributed_sales),
                          clicks=row.clicks, orders=row.orders)
        return report

    return {**result, "scope": scope, "previous": period(start, case.date - timedelta(days=1)),
            "current": period(case.date, end)}


def _gaps(orders, attribution, today):
    gaps = []

    def add(source, days, fields, remedy, required=True):
        if days:
            gaps.append(dict(source=source, days=sorted(set(days)), fields=fields,
                             remedy=remedy, required=required))

    def due(days):
        return [d for d in days if d < today.isoformat()]

    store_fields = ["orders", "sales", "ad_spend"]
    ad_fields = ["spend", "attributed_sales", "clicks", "orders"]
    add("store_daily", due(orders.get("missing_days", [])), store_fields, "补导同店铺、平台和商品的经营日报")
    for field in store_fields:
        invalid = [s["day"] for s in orders["sources"] if s[field] is None or Decimal(str(s[field])) < 0]
        add("store_daily", due(invalid), [field], "核对缺失或负数，修正经营日报")
    start, end = date.fromisoformat(orders["start"]), date.fromisoformat(orders["end"])
    dates = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
    if "reason" in attribution:
        if not attribution.get("candidates"):
            add("ad_facts", due(dates), ad_fields, "补导匹配授权范围的商品级广告日报")
    else:
        periods = (attribution["previous"], attribution["current"])
        add("ad_facts", due([d for p in periods for d in p["missing_days"]]), ad_fields,
            "补导同账户、活动和归因口径的广告日报")
        add("ad_facts", [d for p in periods for d in p["pending_days"]], ["as_of"],
            "等待归因窗口结束后更新日报")
    add("budget_change", dates, ["before", "after", "changed_at"],
        "如需核实预算变更，请提供平台变更记录", required=False)
    return gaps


def _assess(orders, attribution, today):
    notes = []
    evidence = {"budget_change": "unverified", "sample_rule": SAMPLE_RULE,
                "small_sample": None, "cost_per_attributed_order": None}
    if (orders.get("source") != "store_daily" or attribution.get("source") != "ad_facts"
            or any(orders["scope"][k] != attribution.get(k) for k in ("store", "platform", "sku"))
            or any(orders[k] != attribution.get(k) for k in ("start", "end"))):
        return {**evidence, "complete": False,
                "summary": "经营日报与广告日报的来源、商品或日期不匹配，无法联合评估。" + BUDGET_LIMIT}
    evidence["gaps"] = _gaps(orders, attribution, today)
    complete = not any(g["required"] for g in evidence["gaps"])
    if today <= date.fromisoformat(orders["end"]):
        notes.append("观察期尚未结束")
        complete = False
    if orders["status"] != "compared":
        notes.append(orders["reason"])
        complete = False
    else:
        before, after = orders["baseline"], orders["current"]
        notes.append("经营日报推广费 ÷ 总销售额为 " + " → ".join(
            f"{p['ad_spend']} ÷ {p['sales']} = {Decimal(str(p['spend_share'])):.2%}"
            for p in (before, after)))
        notes.append(f"推广费占比变化 {orders['spend_share_change_pp']} 个百分点，"
                     f"经营总订单 {before['orders']} → {after['orders']}")
        if after["orders"] < before["orders"]:
            notes.append("经营总订单下降，未保住订单")
        elif not before["orders"]:
            notes.append("基期经营订单为零，无法评估保单效果")
        elif Decimal(orders["spend_share_change_pp"]) < 0:
            notes.append("经营订单未下降，推广费占比降低，仍需结合归因样本复核")
        else:
            notes.append("经营订单未下降，推广费占比未见降低")
    if "reason" in attribution:
        notes.append(attribution["reason"])
        complete = False
    else:
        periods = [attribution["previous"], attribution["current"]]
        if any(p["missing_days"] for p in periods):
            notes.append("归因日报缺日，请补齐后复查")
            complete = False
        elif any(p["pending_days"] for p in periods):
            notes.append("归因窗口未满，等待来源更新")
            complete = False
        else:
            metrics = [p["metrics"] for p in periods]
            acos = [m["acos"]["value"] for m in metrics]
            counts = [int(m["conversion"]["numerator"]) for m in metrics]
            clicks = [int(m["conversion"]["denominator"]) for m in metrics]
            notes.append("广告日报花费 ÷ 归因销售额为 " + " → ".join(
                f"{m['acos']['numerator']} ÷ {m['acos']['denominator']}" for m in metrics))
            if None in acos:
                notes.append("归因销售额为零，ACOS 不可比")
            else:
                previous, current = map(Decimal, acos)
                notes.append(f"广告归因 ACOS {previous:.2%} → {current:.2%}，"
                             f"变化 {(current - previous) * 100:+.2f} 个百分点")
            notes.append(f"归因订单 {counts[0]} → {counts[1]}，点击 {clicks[0]} → {clicks[1]}")
            if counts[1] < counts[0]:
                notes.append("归因订单下降，存在保单风险")
            cost = cost_comparison(metrics)
            evidence["cost_per_attributed_order"] = cost
            if None in cost["values"]:
                notes.append("有一期归因订单为零，每笔归因订单成本不可比")
            else:
                label = "每笔归因订单成本（广告花费 ÷ 归因订单）" + " → ".join(cost["values"])
                if cost["change_pct"] is not None:
                    label += f"，变化 {cost['change_pct']}%"
                notes.append(label)
            evidence["small_sample"] = sample_warning(m["conversion"] for m in metrics)
            if evidence["small_sample"]:
                notes.append("样本偏少，建议延长观察")
            notes.append(SAMPLE_RULE)
    notes.append("两期变化不能证明因果或利润增加")
    notes.append(BUDGET_LIMIT)
    return {"summary": "。".join(note.rstrip("。") for note in notes) + "。", "complete": complete,
            **evidence}


def run_tool(db: Session, case: Investigation, tool: str, prior: dict, today: date, days: int,
             *, ad_scope: dict | None = None) -> dict:
    """只读同一调查的两期。复查沿用已采纳的广告范围，返回新快照，不覆盖旧证据。"""
    if not 1 <= days <= 90 or not case.sku.strip():
        raise ValueError("需要有效商品及 1 至 90 天的观察期")
    start = case.date - timedelta(days=days)
    end = case.date + timedelta(days=days - 1)
    if tool == "orders":
        return _orders(db, case, start, end, today)
    if tool == "attribution":
        return _attribution(db, case, start, end, today, ad_scope)
    if tool == "assess":
        return _assess(prior["orders"], prior["attribution"], today)
    if tool == "review":
        orders = _orders(db, case, start, end, today)
        attribution = _attribution(db, case, start, end, today, ad_scope or prior["attribution"].get("scope"))
        return {**_assess(orders, attribution, today), "orders": orders, "attribution": attribution}
    raise ValueError("未知调查工具")
