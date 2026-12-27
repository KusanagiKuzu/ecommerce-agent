"""经营调查只记录人工跟进，不改告警状态或平台数据。"""
from datetime import UTC, date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.schemas import UserInfo
from app.db.models import (
    AlertTask, CaseEvent, EvidenceSnapshot, Investigation, StoreDaily,
    StoreMembership, User, utc_now,
)
from app.db.session import begin_immediate, dialect_insert
from app.deps import get_db
from app.importers.tabular import VALID_PLATFORMS

router = APIRouter(prefix="/api/investigations", tags=["经营调查"])


class Signal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alert_id: int = Field(gt=0)
    store: str = Field(max_length=100)
    date: date
    sku: str = Field(min_length=1, max_length=128)
    alert_type: str = Field(min_length=1, max_length=64)


class Transition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(gt=0)
    status: Literal["processing", "needs_data", "completed", "ignored"]


def allowed_stores(db: Session, user: UserInfo) -> dict[str, str]:
    # 导入可能改变历史归属。缺平台、同名多平台或整店数据消失时暂停访问。
    memberships = dict(db.execute(
        select(StoreMembership.store, StoreMembership.platform)
        .join(User).where(User.username == user.username, User.is_active.is_(True))
    ).all())
    if not memberships:
        if user.role != "admin":
            return {}
        # 个人/管理员模式默认可见所有平台唯一的店铺，无需手工写库绑定。
        all_sources: dict[str, set[str]] = {}
        for store, platform in db.execute(select(StoreDaily.store, StoreDaily.platform).distinct()):
            all_sources.setdefault(store, set()).add((platform or "").strip().lower())
        return {
            store: next(iter(plats))
            for store, plats in all_sources.items()
            if store and store == store.strip() and len(plats) == 1 and next(iter(plats)) in VALID_PLATFORMS
        }
    sources: dict[str, set[str]] = {}
    for store, platform in db.execute(
        select(StoreDaily.store, StoreDaily.platform)
        .where(StoreDaily.store.in_(memberships)).distinct()
    ):
        sources.setdefault(store, set()).add((platform or "").strip().lower())
    return {
        store: platform for store, platform in memberships.items()
        if store and store == store.strip() and platform in VALID_PLATFORMS
        and sources.get(store) == {platform}
    }


def _visible(db, user):
    scopes = allowed_stores(db, user)
    return select(Investigation).where(
        tuple_(Investigation.store, Investigation.platform).in_(list(scopes.items()))
    )


def _require(row):
    if row is None:
        raise HTTPException(404, "记录不存在或不在当前店铺权限范围内")
    return row


def _utc(value: datetime) -> str:
    return value.replace(tzinfo=UTC).isoformat()


def _summary(case):
    return {
        "id": case.id, "store": case.store, "platform": case.platform,
        "date": case.date, "sku": case.sku, "alert_type": case.alert_type,
        "owner": case.owner, "status": case.status, "version": case.version,
        "created_at": _utc(case.created_at), "updated_at": _utc(case.updated_at),
    }


def _detail(db, case):
    evidence = _require(db.get(EvidenceSnapshot, case.id))
    events = db.scalars(select(CaseEvent).where(
        CaseEvent.investigation_id == case.id, CaseEvent.version <= case.version
    ).order_by(CaseEvent.version))
    return {
        **_summary(case),
        "evidence": {
            "source": evidence.source, "source_id": evidence.source_id,
            "captured_at": _utc(evidence.captured_at), "severity": evidence.severity,
            "reason": evidence.reason, "rule_context": evidence.rule_context,
        },
        "events": [
            {"version": e.version, "status": e.status, "actor": e.actor,
             "created_at": _utc(e.created_at)} for e in events
        ],
    }


def _record(db, case, user):
    db.add(CaseEvent(
        store=case.store, investigation_id=case.id, version=case.version,
        status=case.status, actor=user.username, created_at=case.updated_at,
    ))
    db.flush()
    result = _detail(db, case)
    db.commit()
    return result


@router.get("")
def list_cases(store: str | None = None, user=Depends(get_current_user), db=Depends(get_db)):
    query = _visible(db, user)
    if store is not None:
        query = query.where(Investigation.store == store)
    return [_summary(row) for row in db.scalars(query.order_by(
        Investigation.updated_at.desc(), Investigation.id.desc()
    ))]


@router.get("/signals")
def list_signals(day: date, store: str, user=Depends(get_current_user), db=Depends(get_db)):
    _require(allowed_stores(db, user).get(store))
    rows = db.scalars(select(AlertTask).filter_by(store=store, date=day).order_by(AlertTask.id))
    return [
        {"alert_id": row.id, "store": row.store, "sku": row.sku,
         "alert_type": row.alert_type, "date": row.date} for row in rows
    ]


@router.get("/{case_id}")
def get_case(case_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    case = _require(db.scalar(_visible(db, user).where(Investigation.id == case_id)))
    return _detail(db, case)


@router.post("")
def open_case(body: Signal, user=Depends(get_current_user), db=Depends(get_db)):
    begin_immediate(db)
    platform = _require(allowed_stores(db, user).get(body.store))
    key = body.model_dump(exclude={"alert_id"})
    _require(db.scalar(select(StoreDaily.id).where(
        StoreDaily.store == body.store, StoreDaily.day == body.date, StoreDaily.sku == body.sku,
    )))
    alert = _require(db.scalar(select(AlertTask).filter_by(
        id=body.alert_id, **key
    ).with_for_update()))
    now = utc_now()
    insert = dialect_insert(db, Investigation).values(
        **key, platform=platform, owner=user.username, status="processing",
        version=1, created_at=now, updated_at=now,
    ).on_conflict_do_nothing(index_elements=["store", "date", "sku", "alert_type"])
    created = db.execute(insert.returning(Investigation.id)).scalar_one_or_none()
    case = _require(db.scalar(select(Investigation).filter_by(**key, platform=platform)))
    if created is None:
        return _detail(db, case)

    context = alert.rule_context or {}
    db.add(EvidenceSnapshot(
        store=case.store, investigation_id=case.id, source="alert_tasks",
        source_id=alert.id, captured_at=now, severity=alert.severity, reason=alert.reason,
        rule_context={k: context[k] for k in (
            "observed", "baseline", "threshold", "unit", "decline_ratio", "trend_3d"
        ) if k in context},
    ))
    return _record(db, case, user)


@router.patch("/{case_id}")
def change_status(case_id: int, body: Transition, user=Depends(get_current_user), db=Depends(get_db)):
    begin_immediate(db)
    case = _require(db.scalar(_visible(db, user).where(
        Investigation.id == case_id
    ).with_for_update()))
    if body.version != case.version:
        raise HTTPException(409, "调查已更新，请刷新后重试")
    if body.status == case.status:
        return _detail(db, case)
    if case.status in {"completed", "ignored"} and body.status != "processing":
        raise HTTPException(409, "请先重新打开调查")
    case.version += 1
    case.status = body.status
    case.updated_at = utc_now()
    return _record(db, case, user)
