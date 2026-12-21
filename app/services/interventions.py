"""当前仍需本人介入的调查。解决后由计划状态自然移出，不写阅读回执。"""
from sqlalchemy import String, and_, case, cast, func, or_, select, true
from sqlalchemy.orm import Session

from app.db.models import BusinessPlan, Investigation, PlanEvent, utc_now
from app.services.business_plans import LIMIT, _iso
from app.services.task_center import _visibility
from app.services.tool_policy import Approval

_TOOLS = {"orders": "经营订单", "attribution": "广告归因", "assess": "综合评估", "review": "自动复查"}


def _describe(row):
    if row.status == "waiting_scope":
        return ("scope", "待选择广告范围", "发现多个广告范围，无法直接合并。请选择账户、活动和归因口径，再重新审批。",
                "选择范围")
    if row.status == "waiting_approval":
        if row.stale:
            return "expired", "审批请求已过期", "请先更新审批请求，再核对查询范围并决定是否批准。", "更新审批请求"
        return "expired", "待重新授权", "原授权或请求已到期，查询尚未恢复。请核对新请求。", "重新审批"
    if row.tool or row.message == "连续中断，请人工重试":
        tool = _TOOLS.get(row.tool, "只读步骤")
        problem = "中断" if row.message == "连续中断，请人工重试" else "失败"
        return ("failure", f"{tool}连续{problem}", f"已尝试 {LIMIT} 次，自动重试已停止。请核对数据源后手动重试。",
                "查看并重试")
    return "access", "调查执行受阻", "调查状态、授权或店铺范围变化。请核对权限后重试，或取消计划。", "核对调查"


def _item(row):
    kind, title, reason, action = _describe(row)
    return dict(plan_id=row.plan_id, version=row.version, case_id=row.case_id, round=row.round or 1,
                store=row.store, platform=row.platform, sku=row.sku, created_at=_iso(row.created_at),
                kind=kind, title=title, reason=reason, action=action)


def list_interventions(db: Session, username: str, *, page=1, page_size=20):
    _, conditions = _visibility(db, username)
    now = utc_now()
    plan, inv, event = BusinessPlan, Investigation, PlanEvent
    stale = and_(plan.status == "waiting_approval", Approval.expires <= now)
    # 旧版本未保存 renewal 标志，兼容当时的两种续签事件。
    renewal = or_(event.detail["renewal"].as_boolean().is_(True),
                  event.message.in_(("请求已过期，请重新核对后批准", "只读授权到期，请重新批准")))
    matches = select(
        event.plan_id, event.version, plan.case_id, plan.status, plan.scope["round"].as_integer().label("round"),
        inv.store, inv.platform, inv.sku, event.message, event.detail["tool"].as_string().label("tool"),
        stale.label("stale"), case((stale, Approval.expires), else_=event.created_at).label("created_at"),
    ).select_from(plan).join(inv, inv.id == plan.case_id).join(
        event, and_(event.plan_id == plan.id, event.version == plan.version)
    ).outerjoin(Approval, Approval.id == plan.approval_id).where(
        *conditions, plan.scope["date"].as_string() == cast(inv.date, String),
        inv.status.not_in(("completed", "ignored")),
        or_(plan.status.in_(("waiting_scope", "blocked")),
            and_(plan.status == "waiting_approval", or_(stale, renewal))),
    ).cte("interventions")

    def order(c):
        return c.created_at.desc(), c.plan_id.desc()

    total = select(func.count().label("total")).select_from(matches).subquery()
    window = select(matches).order_by(*order(matches.c)).offset((page - 1) * page_size).limit(page_size).subquery()
    rows = db.execute(select(total, window).select_from(total.outerjoin(window, true())).order_by(*order(window.c))).all()
    return dict(items=[_item(row) for row in rows if row.plan_id is not None], total=rows[0].total,
                page=page, page_size=page_size, as_of=_iso(now))
