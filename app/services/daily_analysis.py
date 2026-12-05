from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AlertTask, DailyReport, Watch, WatchSnapshot, utc_now
from app.db.repository import (
    operating_rows,
    replace_metrics,
    save_daily_report,
    sync_day_alerts,
)
from app.db.session import begin_immediate
from app.metrics.calculator import calculate_daily_metrics
from app.reports.director import build_director_report
from app.rules.engine import detect_alerts
from app.services.competitors import history_items


def run_daily_analysis(db: Session, day: date) -> dict[str, Any]:
    """执行每日确定性指标计算、异常规则判定、任务状态同步与总监简报构建。"""
    baseline_start = day - timedelta(days=7)
    lookback_start = day - timedelta(days=29)
    rows = operating_rows(db, lookback_start, day)
    summary, metrics = calculate_daily_metrics(day, rows)
    raw_alerts = detect_alerts(metrics)

    if metrics:
        replace_metrics(db, day, metrics)
        alerts = sync_day_alerts(db, day, raw_alerts)
    else:
        alerts = raw_alerts

    brands = sorted({item["store"] for item in alerts})
    director = build_director_report(day.isoformat(), alerts)
    report = {
        "day": day.isoformat(),
        "baseline_start": baseline_start.isoformat(),
        "summary": summary,
        "metrics": metrics,
        "alerts": alerts,
        "director_report": director,
        "competitor_changes": related_changes(db, day) if brands else [],
    }
    payload = jsonable_encoder(report)
    if metrics:
        save_daily_report(db, day, payload)
    return payload


def related_changes(db: Session, day: date) -> list[dict[str, Any]]:
    from app.services.competitors import local_day_bounds

    start, end = local_day_bounds(day - timedelta(days=6))[0], local_day_bounds(day)[1]
    watch_ids = db.scalars(
        select(WatchSnapshot.watch_id)
        .where(WatchSnapshot.captured_at.between(start, end))
        .distinct()
        .order_by(WatchSnapshot.watch_id)
        .limit(30)
    ).all()
    output = []
    for watch in db.scalars(select(Watch).where(Watch.id.in_(watch_ids))):
        for item in history_items(db, watch.id, max_time=end, limit=20):
            if item["changes"] and item["captured_at"] >= start:
                output.append(
                    {
                        "watch_id": watch.id,
                        "name": watch.name,
                        "product_type": watch.product_type,
                        "snapshot_id": item["id"],
                        "changes": item["changes"],
                    }
                )
    return output[:60]


def diagnose_daily_report(
    db: Session, day: date, report: dict[str, Any], operations_agent
) -> dict[str, Any]:
    """执行 AI 经营诊断并将各异常类型的诊断结果回写到 AlertTask 与 DailyReport。"""
    analysis = operations_agent.run(report)
    by_code = {item["alert_type"]: item for item in analysis.get("diagnoses", [])}

    begin_immediate(db)
    current = db.get(DailyReport, day)
    if current is None:
        db.rollback()
        return {**report, "agent_analysis": analysis}

    # 回写每条 AlertTask 的 agent_result
    task_rows = db.scalars(select(AlertTask).where(AlertTask.date == day)).all()
    for task in task_rows:
        matched_diag = by_code.get(task.alert_type)
        if matched_diag:
            task.agent_result = jsonable_encoder(matched_diag)

    stored_data = dict(current.data or report)
    updated_alerts = []
    for alert in stored_data.get("alerts", []):
        diag = by_code.get(alert.get("code") or alert.get("alert_type"))
        updated_alerts.append(
            {**alert, "agent_result": diag} if diag else alert
        )
    director = build_director_report(day.isoformat(), updated_alerts)
    result = jsonable_encoder(
        {
            **stored_data,
            "alerts": updated_alerts,
            "director_report": director,
            "agent_analysis": analysis,
        }
    )
    current.data = result
    current.summary = director["summary"]
    current.risk_count = director["risk_count"]
    current.pending_count = director["pending_count"]
    current.report_data = jsonable_encoder(director)
    current.updated_at = utc_now()
    db.commit()
    return result
