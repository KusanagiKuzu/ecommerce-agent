"""模拟广告日报。预览和确认都由服务端判定修订，事实只追加。"""
import hashlib
import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, select

from app.auth.dependencies import get_current_user
from app.db.models import AdFact, AdImport, StoreMembership, utc_now
from app.db.session import begin_immediate
from app.deps import get_db
from app.importers.ad_report import COLUMNS, parse_report
from app.metrics.ad_attribution import summarize_period
from app.routes.investigations import allowed_stores

router = APIRouter(prefix="/api/ad-reports", tags=["模拟广告日报"])
TTL = timedelta(minutes=30)
LIMIT = 2 * 1024 * 1024
DIMENSIONS = ("store", "account", "site", "timezone", "day", "campaign", "ad_type",
              "window_days", "currency", "level", "object_id")
VALUES = ("spend", "attributed_sales", "clicks", "orders")


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str = Field(max_length=36)


def _platform(db, user, store):
    platform = allowed_stores(db, user).get(store)
    if not platform:
        raise HTTPException(404, "报表不存在或无店铺权限")
    return platform


def _key(row, platform):
    identity = [platform, *(row[field] for field in DIMENSIONS)]
    return hashlib.sha256(json.dumps(identity, default=str).encode()).hexdigest()


def _serialize(row):
    return {
        **row, "day": row["day"].isoformat(), "as_of": row["as_of"].isoformat() + "Z",
        "spend": str(row["spend"]), "attributed_sales": str(row["attributed_sales"]),
    }


def _restore(row):
    return {
        **{k: row[k] for k in COLUMNS}, "line": row["line"],
        "day": date.fromisoformat(row["day"]),
        "as_of": datetime.fromisoformat(row["as_of"]).replace(tzinfo=None),
        "spend": Decimal(row["spend"]), "attributed_sales": Decimal(row["attributed_sales"]),
    }


def _plan(db, rows, platform):
    store = rows[0]["store"]
    scope = (AdFact.store == store, AdFact.platform == platform)
    zones = dict(db.execute(select(AdFact.site, AdFact.timezone).where(*scope).distinct()).all())
    keys = [_key(row, platform) for row in rows]
    latest = select(AdFact.key, func.max(AdFact.revision).label("rev")).where(
        *scope, AdFact.key.in_(keys)
    ).group_by(AdFact.key).subquery()
    current = {fact.key: fact for fact in db.scalars(select(AdFact).join(
        latest, (AdFact.key == latest.c.key) & (AdFact.revision == latest.c.rev)
    ))}
    seen = {}
    plan = []
    for key, row in zip(keys, rows):
        line = row["line"]
        if zones.get(row["site"], row["timezone"]) != row["timezone"]:
            raise HTTPException(409, f"第 {line} 行站点时区与已确认数据不一致")
        old = current.get(key)
        revision = old.revision if old else 0
        if key in seen:
            first = seen[key]
            if any(row[k] != first[k] for k in (*VALUES, "as_of")):
                raise HTTPException(422, f"第 {line} 行与第 {first['line']} 行同一对象数据冲突")
            action, revision = "duplicate", first["revision"]
        elif not old or row["as_of"] > old.as_of:
            action = "revision" if old else "new"
            revision += 1
        elif row["as_of"] < old.as_of:
            action = "stale"
        elif any(row[k] != getattr(old, k) for k in VALUES):
            raise HTTPException(409, f"第 {line} 行同一来源时间下数据冲突，请核实修订时间")
        else:
            action = "duplicate"
        seen.setdefault(key, {**row, "revision": revision})
        plan.append({**_serialize(row), "action": action, "revision": revision})
    return plan


def _result(batch):
    return {"preview_id": batch.id, "store": batch.store, "digest": batch.digest, "rows": batch.rows}


@router.get("/template")
def template(user=Depends(get_current_user)):
    return FileResponse(Path(__file__).parents[1] / "importers/ad_demo.csv",
                        media_type="text/csv", filename="demo.csv")


@router.post("/preview")
def preview(file: UploadFile, user=Depends(get_current_user), db=Depends(get_db)):
    content = file.file.read(LIMIT + 1)
    if len(content) > LIMIT:
        raise HTTPException(413, "广告报表不能超过 2 MB")
    try:
        rows = parse_report(content)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    store = rows[0]["store"]
    platform = _platform(db, user, store)
    batch = AdImport(id=str(uuid4()), store=store, platform=platform, actor=user.username,
                     digest=hashlib.sha256(content).hexdigest(), rows=_plan(db, rows, platform))
    db.execute(delete(AdImport).where(AdImport.confirmed_at.is_(None), AdImport.created_at < utc_now() - TTL))
    db.add(batch)
    db.commit()
    return _result(batch)


@router.post("/confirm")
def confirm(body: Confirmation, user=Depends(get_current_user), db=Depends(get_db)):
    begin_immediate(db)
    batch = db.scalar(select(AdImport).filter_by(
        id=body.preview_id, actor=user.username
    ).with_for_update())
    if not batch:
        raise HTTPException(404, "预览不存在或已过期")
    # PostgreSQL 下同店不同批次按固定顺序锁定成员行，包括首次写入的业务键。
    db.execute(select(StoreMembership.user_id).filter_by(store=batch.store)
               .order_by(StoreMembership.user_id).with_for_update()).all()
    if _platform(db, user, batch.store) != batch.platform:
        raise HTTPException(404, "店铺归属已变化")
    if batch.confirmed_at:
        return _result(batch)
    if batch.created_at < utc_now() - TTL:
        raise HTTPException(409, "预览已过期，请重新预览")
    rows = [_restore(item) for item in batch.rows]
    if _plan(db, rows, batch.platform) != batch.rows:
        raise HTTPException(409, "报表版本已变化，请重新预览")
    for item, row in zip(batch.rows, rows):
        if item["action"] in {"new", "revision"}:
            db.add(AdFact(**row, platform=batch.platform, batch_id=batch.id,
                          key=_key(row, batch.platform), revision=item["revision"]))
    batch.confirmed_at = utc_now()
    db.commit()
    return _result(batch)


@router.get("/history")
def history(store: str, user=Depends(get_current_user), db=Depends(get_db)):
    platform = _platform(db, user, store)
    query = select(AdFact, AdImport.digest, AdImport.actor, AdImport.confirmed_at).join(
        AdImport, AdImport.id == AdFact.batch_id
    ).where(AdFact.store == store, AdFact.platform == platform).order_by(
        AdFact.day.desc(), AdFact.key, AdFact.revision.desc()
    )
    result = []
    seen = set()
    for fact, digest, actor, confirmed in db.execute(query):
        result.append({
            **_serialize({k: getattr(fact, k) for k in COLUMNS}),
            "line": fact.line, "revision": fact.revision, "current": fact.key not in seen,
            "action": "new" if fact.revision == 1 else "revision", "batch_id": fact.batch_id,
            "digest": digest, "actor": actor, "confirmed_at": confirmed.isoformat() + "Z",
        })
        seen.add(fact.key)
    return result


SCOPE_FIELDS = ("platform", *(k for k in DIMENSIONS if k != "day"))


class ReportScope(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=100)
    store: str
    platform: str
    account: str
    site: str
    timezone: str
    campaign: str
    ad_type: str
    window_days: int = Field(ge=1, le=90, strict=True)
    currency: str
    level: Literal["campaign", "product"]
    object_id: str
    first_day: date | None = None
    last_day: date | None = None


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: ReportScope
    start: date
    end: date
    sku: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("start", "end", mode="before")
    @classmethod
    def business_day(cls, value):
        if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
            raise ValueError("经营日须为 YYYY-MM-DD")
        return value


@router.get("/scopes")
def scopes(store: str, sku: str | None = None, user=Depends(get_current_user), db=Depends(get_db)):
    platform = _platform(db, user, store)
    fields = [getattr(AdFact, key) for key in SCOPE_FIELDS]
    query = select(*fields, func.min(AdFact.day).label("first_day"),
                   func.max(AdFact.day).label("last_day")).where(
        AdFact.platform == platform, AdFact.store == store
    )
    if sku is not None:
        query = query.where(AdFact.level == "product", AdFact.object_id == sku)
    return [dict(row) for row in db.execute(query.group_by(*fields).order_by(*fields)).mappings()]


@router.post("/review")
def review(body: ReviewRequest, user=Depends(get_current_user), db=Depends(get_db)):
    scope = body.scope
    count = (body.end - body.start).days + 1
    if not 1 <= count <= 90 or body.start.toordinal() <= count:
        raise HTTPException(422, "请选择 1 至 90 天且可向前对比的区间")
    platform = _platform(db, user, scope.store)
    if scope.platform != platform or (body.sku is not None and (
        scope.level != "product" or scope.object_id != body.sku
    )):
        raise HTTPException(404, "没有匹配的广告报表")
    filters = [getattr(AdFact, k) == getattr(scope, k) for k in SCOPE_FIELDS]
    if db.scalar(select(AdFact.key).where(*filters).limit(1)) is None:
        raise HTTPException(404, "没有匹配的广告报表")
    start = body.start - timedelta(days=count)
    latest = select(AdFact.key, func.max(AdFact.revision).label("rev")).where(
        *filters, AdFact.day.between(start, body.end)
    ).group_by(AdFact.key).subquery()
    rows = db.scalars(select(AdFact).join(
        latest, (AdFact.key == latest.c.key) & (AdFact.revision == latest.c.rev)
    )).all()
    return {
        "scope": scope.model_dump(exclude={"first_day", "last_day"}),
        "current": summarize_period(rows, body.start, body.end),
        "previous": summarize_period(rows, start, body.start - timedelta(days=1)),
    }
