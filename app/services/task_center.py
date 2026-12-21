"""当前成员的经营任务摘要。仅按当前版本关联事件，不展开审批、原始快照或旧轮次。"""
from typing import Literal, get_args

from fastapi import HTTPException
from sqlalchemy import String, and_, case, cast, func, or_, select, true, tuple_
from sqlalchemy.orm import Session

from app.db.models import BusinessPlan, Investigation, PlanEvent, User, utc_now
from app.routes.investigations import allowed_stores
from app.services.business_plans import _ad_scope, _iso
from app.services.tool_policy import Approval

TaskFilter = Literal[
    "all", "attention", "active", "stopped",
    "waiting_scope", "waiting_approval", "waiting_review", "paused", "blocked",
    "ready", "running", "completed", "denied", "cancelled",
]
GROUPS = {
    "attention": ("waiting_scope", "waiting_approval", "blocked", "paused"),
    "active": ("ready", "running"),
    "stopped": ("cancelled", "denied"),
}


def _matches(column, status):
    if status == "all":
        return true()
    return column.in_(GROUPS[status]) if status in GROUPS else column == status


def _summary(plan, investigation, message, updated, expired):
    steps = plan.steps
    summary = next(((s["result"] or {}).get("summary") for s in reversed(steps)
                    if (s["result"] or {}).get("summary")), None)
    scope = _ad_scope(plan) or {}
    return dict(
        case_id=plan.case_id, store=investigation.store, platform=investigation.platform,
        sku=investigation.sku, date=investigation.date.isoformat(), case_status=investigation.status,
        goal=plan.scope["goal"], status=plan.status, round=plan.scope.get("round", 1),
        days=plan.scope["days"], version=plan.version, approval_expired=bool(expired),
        message="请更新审批请求，核对后再批准。" if expired else message, summary=summary,
        account=scope.get("account"), campaign=scope.get("campaign"),
        completed_steps=sum(s["status"] == "completed" for s in steps),
        current_tool=next((s["tool"] for s in steps if s["status"] != "completed"), None),
        attention=plan.status in GROUPS["attention"], updated_at=_iso(updated),
        # 运行态的 wake_at 是内部租约截止时间，不能展示为复查日期。
        wake_at=_iso(plan.wake_at) if plan.status == "waiting_review" else None,
    )


def _visibility(db, username):
    user = db.scalar(select(User).filter_by(username=username, is_active=True))
    if not user:
        raise HTTPException(403, "用户不可用")
    stores = allowed_stores(db, user)
    plan, inv = BusinessPlan, Investigation
    return stores, [
        plan.owner_id == user.id, plan.owner == user.username,
        tuple_(inv.store, inv.platform).in_(list(stores.items())),
        plan.scope["store"].as_string() == inv.store,
        plan.scope["platform"].as_string() == inv.platform,
        plan.scope["sku"].as_string() == inv.sku,
    ]


def attention_count(db: Session, username: str) -> int:
    _, conditions = _visibility(db, username)
    return db.scalar(select(func.count()).select_from(BusinessPlan).join(Investigation).where(
        *conditions, _matches(BusinessPlan.status, "attention")))


def list_tasks(db: Session, username: str, *, status: TaskFilter = "all", store: str = "",
               q: str = "", page: int = 1, page_size: int = 20) -> dict:
    if status not in get_args(TaskFilter) or not 1 <= page_size <= 100 or not 1 <= page <= 1_000_000:
        raise HTTPException(422, "任务筛选条件无效")
    plan, inv, event = BusinessPlan, Investigation, PlanEvent
    stores, conditions = _visibility(db, username)
    if store:
        conditions.append(inv.store == store)
    term = q.strip()
    if term.startswith(("#", "＃")) and term[1:].isdigit():
        conditions.append(cast(inv.id, String) == term[1:])
    elif term:
        columns = (inv.sku, inv.store, plan.scope["goal"].as_string(), cast(inv.id, String))
        conditions.append(or_(*(col.icontains(term, autoescape=True) for col in columns)))

    # 同一语句计算筛选计数与分页，执行器推进状态时二者仍属于同一快照。
    matches = select(plan.id, plan.status, event.created_at, event.message).join(
        inv, plan.case_id == inv.id
    ).join(event, and_(event.plan_id == plan.id, event.version == plan.version)).where(
        *conditions
    ).cte("matching_tasks")
    filters = get_args(TaskFilter)
    totals = select(*(func.count().filter(_matches(matches.c.status, key)).label(key)
                      for key in filters)).select_from(matches).subquery()

    def ordering(rows):
        priority = case((_matches(rows.status, "attention"), 0), else_=1)
        return priority, rows.created_at.desc(), rows.id.desc()

    window = select(matches).where(_matches(matches.c.status, status)).order_by(
        *ordering(matches.c)
    ).offset((page - 1) * page_size).limit(page_size).subquery()
    now = utc_now()
    expired = and_(plan.status == "waiting_approval", Approval.expires <= now)
    query = select(totals, plan, inv, window.c.message, window.c.created_at, expired.label("expired")).select_from(
        totals.outerjoin(window, true())
    ).outerjoin(plan, plan.id == window.c.id).outerjoin(inv, inv.id == plan.case_id).outerjoin(
        Approval, Approval.id == plan.approval_id).order_by(
        *ordering(window.c)
    )
    rows = db.execute(query).all()
    counts = {key: rows[0]._mapping[key] for key in filters}
    items = [_summary(row.BusinessPlan, row.Investigation, row.message, row.created_at, row.expired)
             for row in rows if row.BusinessPlan is not None]
    return dict(items=items, counts=counts, stores=sorted(stores), page=page, page_size=page_size,
                total=counts[status], as_of=_iso(now))
