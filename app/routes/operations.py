from __future__ import annotations

import csv
from datetime import date, datetime, timedelta
from typing import Literal
from zipfile import BadZipFile

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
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
    list_metrics,
    update_alert_status,
    upsert_operating_rows,
)
from app.db.session import begin_immediate
from app.deps import get_db
from app.importers.tabular import MAX_UPLOAD_BYTES, read_operating_rows
from app.services.competitors import SHANGHAI
from app.services.daily_analysis import diagnose_daily_report, run_daily_analysis

router = APIRouter(tags=["经营监控"])


class AlertStatusPatch(BaseModel):
    status: Literal["pending", "processing", "done", "reviewed", "ignored"]


@router.post("/imports/operations")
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
    if result["alerts"] and getattr(request.app.state.llm, "api_key", False):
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
