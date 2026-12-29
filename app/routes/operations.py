from __future__ import annotations

import csv
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from io import StringIO
from typing import Any, Literal
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel
from sqlalchemy import select

from app.agents.llm import ModelError
from app.auth.dependencies import get_current_user
from app.auth.schemas import UserInfo
from app.db.models import DailyReport, StoreDaily
from app.db.repository import (
    delete_daily_run_outputs,
    list_alerts,
    list_finance_rows,
    list_metrics,
    update_alert_status,
    upsert_operating_rows,
)
from app.db.session import begin_immediate
from app.deps import get_db
from app.importers.tabular import MAX_UPLOAD_BYTES, VALID_PLATFORMS, read_operating_rows
from app.metrics.calculator import calculate_finance_metrics
from app.services.competitors import SHANGHAI
from app.services.daily_analysis import diagnose_daily_report, run_daily_analysis

router = APIRouter(tags=["经营监控"])

OPERATIONS_TEMPLATE_HEADERS = [
    "日期",
    "店铺",
    "商品",
    "平台",
    "销量",
    "销售额",
    "商品成本",
    "推广费",
    "平台佣金",
    "物流费",
    "退款金额",
    "访客数",
    "订单数",
    "退款订单数",
    "可售库存",
    "评价摘要",
]

OPERATIONS_TEMPLATE_SAMPLE = [
    "2026-03-01",
    "示例旗舰店",
    "便携降温小风扇-白色",
    "天猫",
    "20",
    "2000.00",
    "800.00",
    "300.00",
    "100.00",
    "60.00",
    "80.00",
    "500",
    "22",
    "1",
    "150",
    "示例评价：发货快包装完好",
]


class AlertStatusPatch(BaseModel):
    status: Literal["pending", "processing", "done", "reviewed", "ignored"]


@router.post("/imports/operations")
@router.post("/api/imports/operations", include_in_schema=False)
def import_operations(
    file: UploadFile = File(...),
    _: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "文件超过 10 MB")
    try:
        rows = read_operating_rows(file.filename or "", content)
    except (ValueError, BadZipFile, InvalidFileException, csv.Error) as exc:
        raise HTTPException(422, f"经营表读取失败：{exc}") from exc
    upsert_operating_rows(db, rows)
    days = sorted({row["day"] for row in rows})
    published = db.scalars(
        select(DailyReport.day).where(DailyReport.day >= days[0])
    ).all()
    if published:
        changed = set(days)
        for day in published:
            if any(day - timedelta(days=offset) in changed for offset in range(30)):
                run_daily_analysis(db, day)
    db.commit()
    return {"rows": len(rows), "days": days}


@router.get("/imports/operations/template")
@router.get("/api/imports/operations/template", include_in_schema=False)
def download_operations_template(
    _: UserInfo = Depends(get_current_user),
):
    buf = StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(OPERATIONS_TEMPLATE_HEADERS)
    writer.writerow(OPERATIONS_TEMPLATE_SAMPLE)
    payload = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return Response(
        content=payload,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="operations-template.csv"',
        },
    )


FINANCE_EXPORT_HEADERS = [
    "日期",
    "平台",
    "销售额",
    "订单数",
    "货品成本",
    "广告花费",
    "平台扣点",
    "物流费",
    "退款金额",
    "毛利",
    "毛利率%",
    "净利",
    "净利率%",
    "推广ROI",
    "保本ROI",
    "投放预警状态",
    "缺失字段提示",
]

_SAFE_CSV_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
_AD_ROI_STATUS_LABELS = {
    "loss_making": "亏本投放预警",
    "healthy": "投放健康",
    "insufficient_data": "数据不足（暂不判定）",
}


def _sanitize_csv_cell(value: Any) -> str:
    """防 CSV 公式注入：非纯数字文本若以危险前缀开头，前置单引号。"""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    if not _SAFE_CSV_NUMBER_RE.fullmatch(text) and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _format_decimal_cell(value: Decimal | None, *, scale: Decimal = Decimal("0.01"), multiplier: Decimal = Decimal("1")) -> str:
    if value is None:
        return ""
    scaled = (Decimal(value) * multiplier).quantize(scale, rounding=ROUND_HALF_UP)
    return f"{scaled:.2f}"


def _strict_orders_sum(rows: list[StoreDaily]) -> int | None:
    if not rows or any(row.orders is None for row in rows):
        return None
    return sum(int(row.orders) for row in rows if row.orders is not None)


def _format_finance_csv_row(
    date_label: str,
    platform_label: str,
    rows: list[StoreDaily],
    metrics: dict[str, Any],
) -> list[str]:
    orders_total = _strict_orders_sum(rows)
    cells: list[Any] = [
        date_label,
        platform_label,
        _format_decimal_cell(metrics.get("sales")),
        "" if orders_total is None else str(orders_total),
        _format_decimal_cell(metrics.get("product_cost")),
        _format_decimal_cell(metrics.get("ad_spend")),
        _format_decimal_cell(metrics.get("platform_fee")),
        _format_decimal_cell(metrics.get("logistics_fee")),
        _format_decimal_cell(metrics.get("refund_amount")),
        _format_decimal_cell(metrics.get("gross_profit")),
        _format_decimal_cell(metrics.get("gross_margin"), multiplier=Decimal("100")),
        _format_decimal_cell(metrics.get("net_profit")),
        _format_decimal_cell(metrics.get("net_margin"), multiplier=Decimal("100")),
        _format_decimal_cell(metrics.get("ad_roi")),
        _format_decimal_cell(metrics.get("breakeven_roi")),
        _AD_ROI_STATUS_LABELS.get(metrics.get("ad_roi_status", ""), "数据不足（暂不判定）"),
        metrics.get("missing_notice") or "",
    ]
    return [_sanitize_csv_cell(cell) for cell in cells]


def _resolve_finance_rows(
    db,
    *,
    days: int,
    platform: str | None,
    store: str | None,
) -> tuple[list[StoreDaily], list[str], tuple[date, date] | None, str | None, str | None]:
    norm_platform = (platform or "").strip().lower() or None
    if norm_platform is not None and norm_platform not in VALID_PLATFORMS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的平台：{platform}，仅支持 {', '.join(sorted(VALID_PLATFORMS))}",
        )
    norm_store = (store or "").strip() or None
    try:
        rows, available_platforms, date_range = list_finance_rows(
            db, days=days, store=norm_store, platform=norm_platform
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return rows, available_platforms, date_range, norm_platform, norm_store


@router.get("/operations/finance/overview")
def finance_overview(
    days: int = Query(30, ge=1, le=365),
    platform: str | None = None,
    store: str | None = None,
    _: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    rows, available_platforms, date_range, norm_platform, norm_store = _resolve_finance_rows(
        db, days=days, platform=platform, store=store
    )

    summary = calculate_finance_metrics(rows)

    by_day = defaultdict(list)
    by_platform = defaultdict(list)
    for row in rows:
        by_day[row.day].append(row)
        plat_key = (row.platform or "unknown").strip().lower() or "unknown"
        by_platform[plat_key].append(row)

    daily = []
    for day_key in sorted(by_day.keys()):
        day_metrics = calculate_finance_metrics(by_day[day_key])
        daily.append(
            {
                "date": day_key.isoformat(),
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
                "spend_share": day_metrics["spend_share"],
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
                "spend_share": plat_metrics["spend_share"],
                "refund_rate": plat_metrics["refund_rate"],
                "missing_fields": plat_metrics["missing_fields"],
                "missing_row_counts": plat_metrics["missing_row_counts"],
                "is_complete": plat_metrics["is_complete"],
                "missing_notice": plat_metrics["missing_notice"],
            }
        )

    return {
        "summary": summary,
        "daily": daily,
        "by_platform": platform_items,
        "available_platforms": available_platforms,
        "filters": {
            "days": days,
            "platform": norm_platform,
            "store": norm_store,
            "start": date_range[0].isoformat() if date_range else None,
            "end": date_range[1].isoformat() if date_range else None,
        },
    }


@router.get("/operations/finance/export")
def export_finance_csv(
    days: int = Query(30, ge=1, le=365),
    platform: str | None = None,
    store: str | None = None,
    _: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    """导出财务利润看板汇总与分日明细 CSV（含 UTF-8 BOM 与公式注入防护）。"""
    rows, _, _, norm_platform, _ = _resolve_finance_rows(
        db, days=days, platform=platform, store=store
    )
    summary = calculate_finance_metrics(rows)

    buf = StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(FINANCE_EXPORT_HEADERS)
    writer.writerow(
        _format_finance_csv_row(
            "汇总",
            norm_platform or "全部平台",
            rows,
            summary,
        )
    )

    by_day_platform: dict[tuple[date, str], list[StoreDaily]] = defaultdict(list)
    for row in rows:
        plat_key = (row.platform or "").strip().lower()
        by_day_platform[(row.day, plat_key)].append(row)

    for day_key, plat_key in sorted(by_day_platform.keys()):
        group_rows = by_day_platform[(day_key, plat_key)]
        group_metrics = calculate_finance_metrics(group_rows)
        writer.writerow(
            _format_finance_csv_row(
                day_key.isoformat(),
                plat_key,
                group_rows,
                group_metrics,
            )
        )

    payload = b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")
    return Response(
        content=payload,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="finance_overview_export.csv"',
        },
    )


@router.get("/reports/dates")
def report_dates(
    _: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    days = db.scalars(
        select(StoreDaily.day).distinct().order_by(StoreDaily.day.desc()).limit(366)
    )
    return list(days)


@router.post("/jobs/daily-run")
def daily_run(
    day: date,
    request: Request,
    auto_diagnose: bool = True,
    _: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    if day > datetime.now(SHANGHAI).date():
        raise HTTPException(422, "日报日期不能晚于今天")
    begin_immediate(db)
    result = run_daily_analysis(db, day)
    if not result["metrics"]:
        raise HTTPException(404, "这天还没有经营数据")
    db.commit()
    if auto_diagnose and result["alerts"] and getattr(request.app.state.llm, "api_key", False):
        try:
            return diagnose_daily_report(
                db, day, result, request.app.state.operations_agent
            )
        except ModelError as exc:
            return {**result, "agent_error": str(exc)}
    return result


@router.delete("/jobs/daily-run")
def reset_daily_run(
    day: date,
    _: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    """清空指定日期已生成的日报、指标快照与异常任务（保留原始经营导入记录）。"""
    return {"day": day.isoformat(), **delete_daily_run_outputs(db, day)}


@router.get("/reports/daily")
def daily_report(
    day: date | None = None,
    _: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    query = select(DailyReport).order_by(DailyReport.day.desc()).limit(1)
    if day:
        query = query.where(DailyReport.day == day)
    row = db.scalar(query)
    if not row:
        raise HTTPException(404, "尚无该日运营日报")
    return row.data


def _fmt_md_num(value: Any) -> str:
    if value is None:
        return "—"
    return str(value)


def _fmt_md_pct(value: Any) -> str:
    if value is None:
        return "—"
    pct_val = (Decimal(str(value)) * Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return f"{pct_val:.2f}%"


def _build_daily_report_markdown(report: dict[str, Any]) -> str:
    report_day = str(report.get("day") or "")
    summary = report.get("summary") or {}
    alerts = report.get("alerts") or []
    metrics = report.get("metrics") or []
    director = report.get("director_report") or {}
    agent_analysis = report.get("agent_analysis") or {}

    lines: list[str] = [
        f"# 运营日报（{report_day}）",
        "",
        f"- 基准期：{report.get('baseline_start') or '—'} 起前七日",
        "",
        "## 核心指标",
        "",
        f"- 销量：{_fmt_md_num(summary.get('units'))}（较前一日 {_fmt_md_pct(summary.get('units_change'))}）",
        f"- 销售额：{_fmt_md_num(summary.get('sales'))}（较前一日 {_fmt_md_pct(summary.get('sales_change'))}）",
        f"- 访客数：{_fmt_md_num(summary.get('visitors'))}",
        f"- 转化率：{_fmt_md_pct(summary.get('conversion'))}",
        f"- 退款率：{_fmt_md_pct(summary.get('refund_rate'))}",
        f"- 异常数量：{len(alerts)}",
        "",
        "## 异常诊断",
        "",
    ]

    if director.get("summary"):
        lines.extend([str(director["summary"]), ""])

    if alerts:
        lines.extend(
            [
                "| 店铺 | 商品 | 级别 | 异常 | 当前 | 基准 | 状态 | 说明 |",
                "| --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for item in alerts:
            code = item.get("code") or item.get("alert_type")
            cur_val = (
                f"{item.get('stock')} 件 / {item.get('value')} 天"
                if code == "stock"
                else _fmt_md_pct(item.get('value'))
            )
            ref_val = (
                f"{item.get('reference')} 天"
                if code == "stock"
                else _fmt_md_pct(item.get("reference"))
            )
            cause = (
                (item.get("agent_result") or {}).get("summary")
                or item.get("reason")
                or item.get("label")
                or "—"
            )
            safe_cause = str(cause).replace("\n", " ").replace("|", "\\|")
            lines.append(
                f"| {item.get('store') or '—'} | {item.get('sku') or '—'} | "
                f"{item.get('severity') or 'medium'} | {item.get('label') or code or '—'} | "
                f"{cur_val} | {ref_val} | {item.get('status') or 'pending'} | {safe_cause} |"
            )
        lines.append("")
    else:
        lines.extend(["当前数据未触发异常。", ""])

    if agent_analysis.get("report"):
        lines.extend(["### AI 排查分析", "", str(agent_analysis["report"]), ""])

    lines.extend(["## 商品经营明细", ""])
    if metrics:
        lines.extend(
            [
                "| 店铺 | 商品 | 销量 | 销量较前日 | 销售额 | 访客 | 订单 | 转化率 | 退款率 | 库存 | 可售天数 |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for item in metrics:
            lines.append(
                f"| {item.get('store') or '—'} | {item.get('sku') or '—'} | "
                f"{_fmt_md_num(item.get('units'))} | {_fmt_md_pct(item.get('units_change'))} | "
                f"{_fmt_md_num(item.get('sales'))} | {_fmt_md_num(item.get('visitors'))} | "
                f"{_fmt_md_num(item.get('orders'))} | {_fmt_md_pct(item.get('conversion'))} | "
                f"{_fmt_md_pct(item.get('refund_rate'))} | {_fmt_md_num(item.get('stock'))} | "
                f"{_fmt_md_num(item.get('stock_days'))} |"
            )
        lines.append("")
    else:
        lines.extend(["暂无商品经营明细。", ""])

    actions: list[str] = []
    for risk in director.get("top_risks") or []:
        for act in risk.get("recommended_actions") or []:
            actions.append(f"- [{risk.get('store', '')} {risk.get('sku', '')}] {act}".strip())
    if not actions and alerts:
        for item in alerts[:10]:
            actions.append(
                f"- 核查 {item.get('store') or '店铺'} {item.get('sku') or ''} 的「{item.get('label') or item.get('code')}」异常并更新处理状态。"
            )
    lines.extend(["## 行动建议", ""])
    if actions:
        lines.extend(actions)
    else:
        lines.append("- 当前经营指标平稳，暂未触发异常告警，建议保持日常监控。")
    lines.append("")
    return "\n".join(lines)


@router.get("/operations/daily-report/export")
def export_daily_report_markdown(
    day: date | None = None,
    _: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    """导出指定或最新运营日报的结构化 Markdown。"""
    query = select(DailyReport).order_by(DailyReport.day.desc()).limit(1)
    if day:
        query = query.where(DailyReport.day == day)
    row = db.scalar(query)
    if not row:
        raise HTTPException(404, "尚无该日运营日报")
    report = row.data or {}
    report_day = str(report.get("day") or row.day.isoformat())
    md_text = _build_daily_report_markdown(report)
    return Response(
        content=md_text.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="daily_report_{report_day}.md"',
        },
    )


@router.post("/reports/daily/diagnose")
def diagnose(
    day: date,
    request: Request,
    _: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    row = db.get(DailyReport, day)
    if not row:
        raise HTTPException(404, "请先生成这天的运营日报")
    source = row.data
    db.rollback()
    if source.get("agent_analysis"):
        return source["agent_analysis"]
    updated = diagnose_daily_report(
        db, day, source, request.app.state.operations_agent
    )
    return updated.get("agent_analysis") or request.app.state.operations_agent.run(source)


@router.get("/metrics/daily")
def get_metrics_daily(
    day: date,
    _: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    return list_metrics(db, day)


@router.get("/alerts")
def get_alerts(
    day: date | None = None,
    status: str | None = None,
    severity: str | None = None,
    _: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    return list_alerts(db, day, status=status, severity=severity)


@router.patch("/alerts/{alert_id}")
def patch_alert(
    alert_id: int,
    payload: AlertStatusPatch,
    _: UserInfo = Depends(get_current_user),
    db=Depends(get_db),
):
    alert = update_alert_status(db, alert_id, payload.status)
    if not alert:
        raise HTTPException(status_code=404, detail="异常任务不存在")
    return {"id": alert.id, "status": alert.status}
