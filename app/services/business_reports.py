"""用已提交的复查事件作为收件箱。只在用户明确确认时写入回执。"""
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import String, and_, cast, func, select, true
from sqlalchemy.orm import Session, aliased

from app.db.models import BusinessPlan, Investigation, PlanEvent, ReportRead, utc_now
from app.db.session import begin_immediate, dialect_insert
from app.metrics.ad_attribution import sample_warning
from app.services.business_plans import _iso
from app.services.task_center import _visibility


def _reports(db, username):
    _, conditions = _visibility(db, username)
    event, plan, inv = PlanEvent, BusinessPlan, Investigation
    detail = event.detail
    scope = detail["snapshot"]["orders"]["scope"]
    return select(
        event.plan_id, event.version, event.created_at, plan.case_id,
        inv.store, inv.platform, inv.sku, inv.status, (plan.version == event.version).label("current"),
    ).select_from(event).join(plan, plan.id == event.plan_id).join(inv, inv.id == plan.case_id).where(
        *conditions, plan.scope["date"].as_string() == cast(inv.date, String),
        detail["status"].as_string() == "completed",
        detail["tool"].as_string() == "review", detail["snapshot"]["complete"].as_boolean().is_(True),
        scope["store"].as_string() == inv.store, scope["platform"].as_string() == inv.platform,
        scope["sku"].as_string() == inv.sku,
    )


def _key(a, b):
    return and_(a.plan_id == b.plan_id, a.version == b.version)


def _item(row):
    snap = row.detail["snapshot"]
    orders, ads = snap["orders"], snap["attribution"]
    start, end = date.fromisoformat(orders["start"]), date.fromisoformat(orders["end"])
    days = ((end - start).days + 1) // 2
    before, after = [ads[k]["metrics"]["conversion"] for k in ("previous", "current")]
    risk = (orders["current"]["orders"] < orders["baseline"]["orders"]
            or int(after["numerator"]) < int(before["numerator"]))
    small = snap["small_sample"] if "small_sample" in snap else sample_warning((before, after))
    if row.status in ("completed", "ignored"):
        action = "调查已结束，如需继续复查，请先重新打开调查。"
    elif not row.current:
        action = "已有新一轮调查，请查看最新进度。"
    elif small and days < 30:
        proposed = min(30, days * 2)
        due = start + timedelta(days=days + proposed)
        action = (f"建议延长至两期各 {proposed} 天，需重新审批。"
                  f"新观察期于北京时间 {due} 零点结束，审批与观察期均完成后复查。")
    elif risk:
        action = "请核对投放变更与订单下降原因，再决定是否结案。"
    else:
        action = "请核对样本和同期变更，人工判断是否结案。"
    return dict(plan_id=row.plan_id, version=row.version, case_id=row.case_id, current=row.current,
                store=row.store, platform=row.platform, sku=row.sku, round=row.round, days=days,
                summary=f"{start} 至 {end}，{snap['summary']}", risk=risk, recommendation=action,
                created_at=_iso(row.created_at), read_at=_iso(row.read_at))


def list_reports(db: Session, username: str, *, unread_only=False, page=1, page_size=20):
    # 合计、未读和列表共享语句快照。仅对本页提取证据和计算轮次，兼容早期事件。
    matches = _reports(db, username).outerjoin(ReportRead, _key(PlanEvent, ReportRead)).add_columns(
        ReportRead.read_at).cte("reports")
    cols = matches.c
    totals = select(func.count().label("total"),
                    func.count().filter(cols.read_at.is_(None)).label("unread")).select_from(matches).subquery()

    def order(c):
        return c.created_at.desc(), c.plan_id.desc(), c.version.desc()

    window = select(matches).where(cols.read_at.is_(None) if unread_only else true()).order_by(
        *order(cols)).limit(page_size).offset((page - 1) * page_size).subquery()
    prior = aliased(PlanEvent)
    number = select(func.count() + 1).where(
        prior.plan_id == window.c.plan_id, prior.version < window.c.version,
        prior.detail["status"].as_string() == "archived").correlate(window).scalar_subquery()
    query = select(totals, window, PlanEvent.detail, number.label("round")).select_from(
        totals.outerjoin(window, true())).outerjoin(PlanEvent, _key(PlanEvent, window.c)).order_by(*order(window.c))
    rows = db.execute(query).all()
    return dict(items=[_item(r) for r in rows if r.plan_id is not None], unread=rows[0].unread,
                total=rows[0].unread if unread_only else rows[0].total, page=page, page_size=page_size,
                as_of=_iso(utc_now()))


def mark_read(db: Session, username: str, plan_id: int, version: int):
    begin_immediate(db)
    report = _reports(db, username).where(PlanEvent.plan_id == plan_id, PlanEvent.version == version)
    if not db.execute(report).first():
        raise HTTPException(404, "汇报不存在或无权查看")
    db.execute(dialect_insert(db, ReportRead).values(
        plan_id=plan_id, version=version, read_at=utc_now()).on_conflict_do_nothing())
    timestamp = db.get(ReportRead, (plan_id, version)).read_at
    db.commit()
    return {"read_at": _iso(timestamp)}
