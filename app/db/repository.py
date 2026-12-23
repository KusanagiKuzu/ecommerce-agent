from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import AlertTask, DailyReport, SkuMetricsDaily, StoreDaily, utc_now
from app.db.session import dialect_insert
from app.importers.tabular import VALID_PLATFORMS
from app.reports.director import build_director_report

VALID_ALERT_STATUSES = {"pending", "processing", "done", "reviewed", "ignored"}
ALERT_TYPE_LABELS = {
    "stock": "库存不足",
    "conversion": "转化率下滑",
    "refund_rate": "退款率上升",
    "orders_drop": "订单下降",
    "sales_drop": "销量骤降",
    "sales_declining_3d": "连续销量下滑",
}


def upsert_operating_rows(db: Session, rows: list[dict[str, Any]]) -> None:
    groups = defaultdict(list)
    for row in sorted(rows, key=lambda item: (item["day"], item["store"], item["sku"])):
        groups[tuple(sorted(row))].append(row)
    for columns, values in sorted(groups.items()):
        batch_size = 999 // len(columns)
        for start in range(0, len(values), batch_size):
            statement = dialect_insert(db, StoreDaily).values(values[start : start + batch_size])
            db.execute(
                statement.on_conflict_do_update(
                    index_elements=["day", "store", "sku"],
                    set_={
                        field: statement.excluded[field]
                        for field in columns
                        if field not in {"day", "store", "sku"}
                    },
                )
            )


def operating_rows(db: Session, start: date, end: date) -> list[StoreDaily]:
    return list(
        db.scalars(
            select(StoreDaily)
            .where(StoreDaily.day.between(start, end))
            .order_by(StoreDaily.day, StoreDaily.id)
        ).all()
    )


def list_finance_rows(
    db: Session,
    *,
    days: int = 30,
    store: str | None = None,
    platform: str | None = None,
) -> tuple[list[StoreDaily], list[str], tuple[date, date] | None]:
    """按周期、店铺与平台筛选 StoreDaily 记录，返回记录列表、可用平台与起止日期。"""
    norm_store = str(store or "").strip() or None
    norm_platform = str(platform or "").strip().lower() or None
    if norm_platform is not None and norm_platform not in VALID_PLATFORMS:
        raise ValueError(
            f"不支持的平台筛选：{platform}，仅支持 {', '.join(sorted(VALID_PLATFORMS))}"
        )

    avail_stmt = (
        select(func.lower(StoreDaily.platform))
        .where(StoreDaily.platform.is_not(None), StoreDaily.platform != "")
        .distinct()
    )
    if norm_store:
        avail_stmt = avail_stmt.where(StoreDaily.store == norm_store)
    available_platforms = sorted(
        {str(item).strip().lower() for item in db.scalars(avail_stmt).all() if item}
    )

    stmt = select(StoreDaily)
    if norm_store:
        stmt = stmt.where(StoreDaily.store == norm_store)
    if norm_platform:
        stmt = stmt.where(func.lower(StoreDaily.platform) == norm_platform)

    end = db.scalar(stmt.with_only_columns(func.max(StoreDaily.day)))
    if end is None:
        return [], available_platforms, None
    start = end - timedelta(days=days - 1)
    rows = list(
        db.scalars(
            stmt.where(StoreDaily.day.between(start, end)).order_by(
                StoreDaily.day, StoreDaily.id
            )
        ).all()
    )
    return rows, available_platforms, (start, end)


def replace_metrics(db: Session, run_date: date, metrics: list[dict[str, Any]]) -> None:
    db.execute(delete(SkuMetricsDaily).where(SkuMetricsDaily.date == run_date))
    for row in metrics:
        db.add(
            SkuMetricsDaily(
                store=str(row.get("store") or ""),
                sku=str(row["sku"]),
                date=run_date,
                metrics=jsonable_encoder(row),
            )
        )


def list_metrics(db: Session, run_date: date) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(SkuMetricsDaily).where(SkuMetricsDaily.date == run_date)
    ).all()
    return [row.metrics for row in rows]


def sync_day_alerts(
    db: Session, run_date: date, alerts: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """同步当日异常任务表，保留已人工跟进的 status 与已有 AI 诊断结果，并清理不再命中的旧告警。"""
    existing_rows = db.scalars(
        select(AlertTask).where(AlertTask.date == run_date)
    ).all()
    by_key = {(row.store, row.sku, row.alert_type): row for row in existing_rows}

    active_keys: set[tuple[str, str, str]] = set()
    enriched: list[dict[str, Any]] = []

    for alert in alerts:
        store = str(alert.get("store") or "")
        sku = str(alert["sku"])
        alert_type = str(alert.get("alert_type") or alert.get("code"))
        key = (store, sku, alert_type)
        active_keys.add(key)

        task = by_key.get(key)
        encoded_context = jsonable_encoder(alert.get("rule_context") or {})
        if task is None:
            task = AlertTask(
                date=run_date,
                store=store,
                sku=sku,
                alert_type=alert_type,
                severity=str(alert.get("severity") or "medium"),
                reason=str(alert.get("reason") or alert.get("label") or ""),
                rule_context=encoded_context,
                status="pending",
                agent_result={},
            )
            db.add(task)
            db.flush()
            by_key[key] = task
        else:
            task.severity = str(alert.get("severity") or "medium")
            task.reason = str(alert.get("reason") or alert.get("label") or "")
            task.rule_context = encoded_context

        enriched.append(
            {
                **alert,
                "id": task.id,
                "status": task.status,
                "agent_result": task.agent_result or {},
            }
        )

    for key, old_row in by_key.items():
        if key not in active_keys:
            db.delete(old_row)

    return enriched


def update_alert_status(db: Session, alert_id: int, status: str) -> AlertTask | None:
    if status not in VALID_ALERT_STATUSES:
        raise ValueError("无效的异常任务状态")
    task = db.get(AlertTask, alert_id)
    if task is None:
        return None
    task.status = status

    # 同步当日日报快照中的告警状态与待处理计数
    report_row = db.get(DailyReport, task.date)
    if report_row and isinstance(report_row.data, dict):
        data = dict(report_row.data)
        updated_alerts = []
        for item in data.get("alerts", []):
            if item.get("id") == alert_id or (
                item.get("store") == task.store
                and item.get("sku") == task.sku
                and (item.get("code") == task.alert_type or item.get("alert_type") == task.alert_type)
            ):
                updated_alerts.append({**item, "id": task.id, "status": status})
            else:
                updated_alerts.append(item)
        director = build_director_report(task.date.isoformat(), updated_alerts)
        data["alerts"] = updated_alerts
        data["director_report"] = director
        report_row.data = jsonable_encoder(data)
        report_row.summary = director["summary"]
        report_row.risk_count = director["risk_count"]
        report_row.pending_count = director["pending_count"]
        report_row.report_data = jsonable_encoder(director)
        report_row.updated_at = utc_now()

    db.commit()
    return task


def list_alerts(
    db: Session,
    run_date: date | None = None,
    *,
    status: str | None = None,
    severity: str | None = None,
) -> list[dict[str, Any]]:
    stmt = select(AlertTask)
    if run_date:
        stmt = stmt.where(AlertTask.date == run_date)
    if status and status != "all":
        stmt = stmt.where(AlertTask.status == status)
    if severity and severity != "all":
        stmt = stmt.where(AlertTask.severity == severity)
    rows = db.scalars(stmt.order_by(AlertTask.date.desc(), AlertTask.id)).all()
    return [_alert_dict(row) for row in rows]


def save_daily_report(db: Session, day: date, data: dict[str, Any]) -> None:
    alerts = data.get("alerts", [])
    director = data.get("director_report") or build_director_report(day.isoformat(), alerts)
    payload = jsonable_encoder({**data, "director_report": director})
    statement = dialect_insert(db, DailyReport).values(
        day=day,
        summary=director["summary"],
        risk_count=director["risk_count"],
        pending_count=director["pending_count"],
        report_data=director,
        data=payload,
        updated_at=utc_now(),
    )
    db.execute(
        statement.on_conflict_do_update(
            index_elements=["day"],
            set_={
                "summary": statement.excluded.summary,
                "risk_count": statement.excluded.risk_count,
                "pending_count": statement.excluded.pending_count,
                "report_data": statement.excluded.report_data,
                "data": statement.excluded.data,
                "updated_at": statement.excluded.updated_at,
            },
        )
    )


def delete_daily_run_outputs(db: Session, run_date: date) -> dict[str, int]:
    deleted_alerts = (
        db.execute(delete(AlertTask).where(AlertTask.date == run_date)).rowcount or 0
    )
    deleted_reports = (
        db.execute(delete(DailyReport).where(DailyReport.day == run_date)).rowcount or 0
    )
    deleted_metrics = (
        db.execute(delete(SkuMetricsDaily).where(SkuMetricsDaily.date == run_date)).rowcount
        or 0
    )
    db.commit()
    return {
        "deleted_alerts": deleted_alerts,
        "deleted_reports": deleted_reports,
        "deleted_metrics": deleted_metrics,
    }


def _alert_dict(row: AlertTask) -> dict[str, Any]:
    return {
        "id": row.id,
        "date": row.date.isoformat(),
        "store": row.store,
        "sku": row.sku,
        "code": row.alert_type,
        "alert_type": row.alert_type,
        "label": ALERT_TYPE_LABELS.get(row.alert_type, row.alert_type),
        "severity": row.severity,
        "reason": row.reason,
        "rule_context": row.rule_context or {},
        "status": row.status,
        "agent_result": row.agent_result or {},
    }
