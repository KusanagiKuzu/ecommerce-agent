"""持久广告调查。所有变更先锁计划，版本号同时充当领取凭证。"""
import asyncio
import logging
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.models import BusinessPlan, CaseEvent, EvidenceSnapshot, Investigation, PlanEvent, StoreDaily, User, utc_now
from app.db.session import begin_immediate, dialect_insert
from app.routes.investigations import allowed_stores
from app.services.tool_policy import Approval, Turn, descriptor, digest, evaluate

SHANGHAI = timedelta(hours=8)
LEASE = timedelta(seconds=60)
LIMIT = 3
GRAPH = {"orders": [], "attribution": [], "assess": ["orders", "attribution"], "review": ["assess"]}
DEFAULT_STEPS = [dict(tool=k, depends_on=v) for k, v in GRAPH.items()]
ACTIONS = {
    "waiting_scope": ["deny", "cancel"],
    "waiting_approval": ["approve", "deny", "cancel"],
    "ready": ["pause", "cancel"], "running": ["pause", "cancel"],
    "waiting_review": ["pause", "cancel"], "paused": ["resume", "cancel"],
    "blocked": ["retry", "cancel"],
}


def _steps(steps):
    seen = set()
    validated = []
    for step in steps if isinstance(steps, list) else []:
        if not isinstance(step, dict) or set(step) != {"tool", "depends_on"}:
            break
        name, deps = step["tool"], step["depends_on"]
        if (not isinstance(name, str) or name not in GRAPH or name in seen
                or not isinstance(deps, list) or not all(isinstance(d, str) for d in deps)
                or sorted(deps) != sorted(GRAPH[name]) or not seen.issuperset(deps)):
            break
        seen.add(name)
        validated.append(dict(**step, status="pending", attempts=0, result=None))
    else:
        if seen == GRAPH.keys():
            return validated
    raise HTTPException(422, "请按依赖安排经营订单、广告归因、评估和复查四步")


def _scope(case, goal, days, steps):
    return dict(store=case.store, platform=case.platform, sku=case.sku, date=case.date.isoformat(),
                case_id=case.id, goal=goal, days=days, timezone="Asia/Shanghai",
                skill="ad-audit/v1", objective="推广费占比下降且经营总订单不下降",
                tools=[s["tool"] for s in steps], max_attempts=LIMIT, external_cost=0)


def _due(case, p):
    return datetime.combine(case.date + timedelta(days=p.scope["days"]), time.min) - SHANGHAI


def _access(db, username, case_id):
    user = db.scalar(select(User).filter_by(username=username, is_active=True))
    case = db.get(Investigation, case_id)
    if not user or not case or allowed_stores(db, user).get(case.store) != case.platform:
        raise HTTPException(404, "调查不存在或无权访问")
    return user, case


def _policy(db, p):
    turn = Turn(None, p.owner, p.conversation)
    return all(evaluate(db, turn, descriptor(None, name, {}), digest(p.scope)) != "deny"
               for name in ("query_finance", "query_sales", "query_traffic"))


def _event(db, p, status, message, now, *, actor="AURA", wake=None, **detail):
    p.version += 1
    p.status, p.wake_at = status, wake
    db.add(PlanEvent(plan_id=p.id, version=p.version, actor=actor, message=message,
                     created_at=now, detail=dict(status=status, **detail)))
    db.flush()


def _ask(db, p, now, message, actor="AURA", *, renewal=False):
    p.approval_id = str(uuid4())
    item = descriptor(None, "query_finance", {})
    db.add(Approval(id=p.approval_id, owner=p.owner, conversation=p.conversation,
                    tool=item["tool"], version=item["version"], arguments_hash=digest(p.scope),
                    label="广告调查及自动复查", reason="只读两期经营和广告数据",
                    preview=p.scope, status="plan_pending", expires=now + timedelta(days=1)))
    _event(db, p, "waiting_approval", message, now, actor=actor, scope=p.scope, approval=p.approval_id,
           renewal=renewal)


def _iso(dt):
    return dt.replace(tzinfo=UTC).isoformat() if dt else None


def _ad_scope(p):
    if p.scope.get("ad_scope"):
        return p.scope["ad_scope"]
    for step in reversed(p.steps):
        result = step["result"] or {}
        if step["tool"] == "review":
            result = result.get("attribution", {})
        if step["tool"] in ("review", "attribution") and result.get("scope"):
            return result["scope"]


def _can_extend(p):
    return p.status in ("completed", "waiting_review") and p.scope["days"] < 30


def _view(db, p):
    events = db.scalars(select(PlanEvent).filter_by(plan_id=p.id).where(
        PlanEvent.version <= p.version).order_by(PlanEvent.version)).all()
    scope = {**p.scope, "round": p.scope.get("round", 1), "ad_scope": _ad_scope(p)}
    actions = ACTIONS.get(p.status, [])
    if p.status == "waiting_approval" and db.get(Approval, p.approval_id).expires <= utc_now():
        actions = ["renew", "deny", "cancel"]
    return dict(**scope, version=p.version, owner=p.owner, status=p.status,
                candidates=events[-1].detail["candidates"] if p.status == "waiting_scope" else [],
                can_extend=_can_extend(p),
                history=[e.detail["archive"] for e in events if "archive" in e.detail],
                wake_at=_iso(p.wake_at), steps=p.steps, actions=actions,
                events=[dict(version=e.version, actor=e.actor, message=e.message,
                             created_at=_iso(e.created_at),
                             detail={k: v for k, v in e.detail.items() if k not in ("archive", "candidates")})
                        for e in events])


def read(db, username, case_id):
    user, _ = _access(db, username, case_id)
    p = db.scalar(select(BusinessPlan).filter_by(case_id=case_id, owner_id=user.id))
    return _view(db, p) if p else None


def _validate_goal(goal, days):
    if type(days) is not int or not 1 <= days <= 30 or not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 300:
        raise HTTPException(422, "请填写调查目标和 1 至 30 天观察期")


def propose(db, username, case_id, goal, days, steps, conversation_id=None):
    _validate_goal(goal, days)
    steps = _steps(steps)
    begin_immediate(db)
    p = _insert_plan(db, username, case_id, goal, days, steps, conversation_id)
    result = _view(db, p)
    db.commit()
    return result


def _insert_plan(db, username, case_id, goal, days, steps, conversation_id=None):
    user, case = _access(db, username, case_id)
    if case.status in ("completed", "ignored"):
        raise HTTPException(409, "请先重新打开调查")
    p = BusinessPlan(case_id=case_id, owner=username, owner_id=user.id, version=0,
                     conversation=conversation_id or f"case:{case_id}", status="ready",
                     steps=steps, scope=_scope(case, goal.strip(), days, steps), approval_id="")
    if not _policy(db, p):
        raise HTTPException(403, "工具权限已拒绝此调查")
    db.add(p)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "已有调查计划，请查看进度") from None
    _ask(db, p, utc_now(), "已制定四步调查计划，等候授权", username)
    return p


def propose_advice(db, username, *, title, summary, store, sku, platform, action_type):
    """同一成员、商品、数据日和建议共用一份待审批计划。"""
    begin_immediate(db)
    user = db.scalar(select(User).filter_by(username=username, is_active=True))
    actual = allowed_stores(db, user).get(store) if user else None
    if not actual or (platform and platform != actual):
        raise HTTPException(403, "请核对店铺权限和所属平台")
    row = db.scalar(select(StoreDaily).filter_by(store=store, sku=sku).order_by(StoreDaily.day.desc()))
    if row is None:
        raise HTTPException(422, "该店铺没有这款商品的经营记录")
    goal = "。".join(filter(None, (title, summary)))
    key = digest([user.id, action_type, title, summary])
    now = utc_now()
    identity = dict(store=store, date=row.day, sku=sku, alert_type="工作台建议-" + key[:24])
    insert = dialect_insert(db, Investigation).values(
        **identity, platform=actual, owner=username, status="processing", version=1,
        created_at=now, updated_at=now,
    ).on_conflict_do_nothing(index_elements=["store", "date", "sku", "alert_type"])
    case_id = db.scalar(insert.returning(Investigation.id))
    if case_id is None:
        plan = db.scalar(select(BusinessPlan).join(Investigation).filter_by(**identity, platform=actual)
                         .where(BusinessPlan.owner_id == user.id, BusinessPlan.owner == username))
        if not plan:
            raise HTTPException(409, "该建议已有关联调查，请核对任务中心")
    else:
        db.add(CaseEvent(store=store, investigation_id=case_id, version=1, actor=username,
                         status="processing", created_at=now))
        db.add(EvidenceSnapshot(store=store, investigation_id=case_id, source="store_daily",
                                source_id=row.id, captured_at=now, severity="info", reason=goal[:512],
                                rule_context={"action_type": action_type, "title": title, "summary": summary}))
        plan = _insert_plan(db, username, case_id, goal[:300], 7, _steps(DEFAULT_STEPS))
    result = {"task_id": plan.id, "status": plan.status, "path": "/tasks"}
    db.commit()
    return result


def _valid_scope(p, case, approval):
    # 兼容首期已签发的审批，不为历史范围补写默认字段而改变摘要。
    expected = _scope(case, p.scope["goal"], p.scope["days"], p.steps)
    expected.update({key: p.scope[key] for key in ("round", "ad_scope") if key in p.scope})
    return (case.status not in ("completed", "ignored")
            and p.scope == expected
            and approval.owner == p.owner and approval.arguments_hash == digest(p.scope)
            and approval.version == descriptor(None, "query_finance", {})["version"])


def revise(db, username, case_id, version, goal, days):
    """首次领取前可更换窗口，原请求和批准均作废。"""
    _validate_goal(goal, days)
    begin_immediate(db)
    user, case = _access(db, username, case_id)
    p = db.scalar(select(BusinessPlan).filter_by(case_id=case_id, owner_id=user.id).with_for_update())
    if (not p or version != p.version or p.status not in ("waiting_approval", "ready", "paused")
            or p.scope.get("round", 1) != 1 or p.scope.get("ad_scope")
            or any(s["attempts"] or s["result"] is not None for s in p.steps)):
        raise HTTPException(409, "计划已变化或已开始执行，请刷新")
    grant = db.get(Approval, p.approval_id)
    if not _valid_scope(p, case, grant) or not _policy(db, p):
        raise HTTPException(403, "调查范围或权限已变化")
    grant.status = "cancelled"
    p.scope = _scope(case, goal.strip(), days, p.steps)
    _ask(db, p, utc_now(), "已修订计划，原审批失效，请重新核对", username)
    result = _view(db, p)
    db.commit()
    return result


def _lock_for_amendment(db, username, case_id, version):
    begin_immediate(db)
    user, case = _access(db, username, case_id)
    p = db.scalar(select(BusinessPlan).filter_by(case_id=case_id, owner_id=user.id).with_for_update())
    if not p or version != p.version:
        raise HTTPException(409, "计划状态已变化，请刷新")
    grant = db.get(Approval, p.approval_id)
    if not grant or not _valid_scope(p, case, grant) or not _policy(db, p):
        raise HTTPException(403, "调查范围或权限已变化")
    return p, grant


def _reapprove(db, p, username, now, message):
    if not _policy(db, p):
        raise HTTPException(403, "新范围的工具权限已拒绝")
    _ask(db, p, now, message, username)
    result = _view(db, p)
    db.commit()
    return result


def select_scope(db, username, case_id, version, candidate_id, now=None):
    p, _ = _lock_for_amendment(db, username, case_id, version)
    if p.status != "waiting_scope":
        raise HTTPException(409, "当前没有待选择的广告范围")
    event = db.get(PlanEvent, (p.id, p.version))
    selected = next((c["scope"] for c in event.detail["candidates"] if c["id"] == candidate_id), None)
    if not selected:
        raise HTTPException(422, "请从本次调查候选中选择广告范围")
    p.scope = {**p.scope, "ad_scope": selected}
    return _reapprove(db, p, username, now or utc_now(), "已选定广告范围，请核对后重新批准")


def extend(db, username, case_id, version, days, now=None):
    p, grant = _lock_for_amendment(db, username, case_id, version)
    if not _can_extend(p):
        raise HTTPException(409, "仅可延长等待复查或已完成复查的计划")
    if type(days) is not int or not p.scope["days"] < days <= 30:
        raise HTTPException(422, "新观察期须长于本轮且不超过 30 天")
    now = now or utc_now()
    number = p.scope.get("round", 1)
    pinned = _ad_scope(p)
    archive = dict(round=number, days=p.scope["days"], steps=p.steps, ad_scope=pinned,
                   status=p.status, wake_at=_iso(p.wake_at), approval=p.approval_id)
    if grant.status == "plan_allowed":
        grant.status = "cancelled"
    _event(db, p, "archived", f"已保存第 {number} 轮证据，原定复查停止", now,
           actor=username, archive=archive)
    p.steps = _steps([dict(tool=s["tool"], depends_on=s["depends_on"]) for s in p.steps])
    p.scope = {**p.scope, "round": number + 1, "days": days, "ad_scope": pinned}
    return _reapprove(db, p, username, now, f"第 {number + 1} 轮两期各 {days} 天，请重新批准")


def change(db, username, case_id, version, action, now=None):
    begin_immediate(db)
    user, case = _access(db, username, case_id)
    p = db.scalar(select(BusinessPlan).filter_by(case_id=case_id, owner_id=user.id).with_for_update())
    now = now or utc_now()
    allowed = ACTIONS.get(p.status, []) if p else []
    if not p or version != p.version or ("approve" if action == "renew" else action) not in allowed:
        raise HTTPException(409, "计划状态已变化，请刷新")
    grant = db.get(Approval, p.approval_id)
    if action in ("deny", "cancel"):
        grant.status = "deny" if action == "deny" else "cancelled"
        _event(db, p, "denied" if action == "deny" else "cancelled",
               "已拒绝查询" if action == "deny" else "已取消计划", now, actor=username)
    elif action == "pause":
        _event(db, p, "paused", "已暂停，当前领取失效", now, actor=username)
    elif not _valid_scope(p, case, grant) or not _policy(db, p):
        raise HTTPException(403, "调查已关闭、范围或权限已变化")
    elif action == "renew" or (action == "approve" and grant.expires <= now):
        if grant.status != "plan_pending" or grant.expires > now:
            raise HTTPException(409, "审批请求状态已变化，请刷新")
        grant.status = "expired"
        _ask(db, p, now, "请求已过期，请重新核对后批准", renewal=True)
    else:
        if action == "approve":
            if grant.status != "plan_pending":
                raise HTTPException(409, "审批状态已变化")
            grant.status = "plan_allowed"
            grant.expires = max(now, _due(case, p)) + timedelta(days=7)
        if action == "retry":
            steps = deepcopy(p.steps)
            step = next(s for s in steps if s["status"] != "completed")
            step.update(attempts=0, status="pending")
            p.steps = steps
        _event(db, p, "ready", {"approve": "已批准两期只读查询及复查", "resume": "继续执行",
                                "retry": "人工重试"}[action], now, actor=username, wake=now,
               expires=_iso(grant.expires))
    result = _view(db, p)
    db.commit()
    return result



@dataclass(frozen=True)
class Claim:
    plan_id: int
    version: int
    tool: str


def _check(db, p, now, *, record=True):
    case = db.get(Investigation, p.case_id)
    user = db.get(User, p.owner_id)
    grant = db.get(Approval, p.approval_id)
    if (not user or not user.is_active or user.username != p.owner
            or allowed_stores(db, user).get(case.store) != case.platform
            or not grant or not _valid_scope(p, case, grant) or not _policy(db, p)
            or grant.status != "plan_allowed"):
        if record:
            _event(db, p, "blocked", "调查、授权或店铺范围已变化，请人工核对", now)
    elif grant.expires <= now:
        if record:
            grant.status = "expired"
            _ask(db, p, now, "只读授权到期，请重新批准", renewal=True)
    else:
        return case


def _current(steps):
    return next(s for s in steps if s["status"] != "completed")


def claim_step(sessions, clock=utc_now):
    with sessions.begin() as db:
        begin_immediate(db)
        now = clock()
        p = db.scalar(select(BusinessPlan).where(BusinessPlan.wake_at <= now).order_by(
            BusinessPlan.wake_at, BusinessPlan.id).limit(1).with_for_update(skip_locked=True))
        if not p:
            return
        case = _check(db, p, now)
        if not case:
            return
        steps = deepcopy(p.steps)
        step = _current(steps)
        if step["tool"] == "review" and now < _due(case, p):
            _event(db, p, "waiting_review", "观察期未满", now, wake=_due(case, p))
            return
        if step["attempts"] >= LIMIT:
            step["status"] = "blocked"
            p.steps = steps
            _event(db, p, "blocked", "连续中断，请人工重试", now, tool=step["tool"])
            return
        step.update(status="running", attempts=step["attempts"] + 1)
        p.steps = steps
        _event(db, p, "running", "已领取只读步骤", now, wake=now + LEASE,
               tool=step["tool"], attempt=step["attempts"])
        return Claim(p.id, p.version, step["tool"])


def _matches(p, claim, now):
    return (p and p.version == claim.version and p.status == "running"
            and now < p.wake_at and _current(p.steps)["tool"] == claim.tool)


def finish_step(sessions, claim, result, clock=utc_now):
    with sessions.begin() as db:
        begin_immediate(db)
        p = db.get(BusinessPlan, claim.plan_id, with_for_update=True)
        now = clock()
        if not _matches(p, claim, now):
            return False
        case = _check(db, p, now)
        if not case:
            return False
        steps = deepcopy(p.steps)
        step = _current(steps)
        if result is None:
            stop = step["attempts"] >= LIMIT
            step["status"] = "blocked" if stop else "pending"
            p.steps = steps
            _event(db, p, "blocked" if stop else "ready",
                   "读取失败，请人工重试" if stop else "读取失败，稍后重试", now,
                   wake=None if stop else now + timedelta(seconds=10 * step["attempts"]), tool=claim.tool)
            return False
        ads = result.get("attribution", {}) if claim.tool == "review" else result
        if claim.tool in ("attribution", "review") and ads.get("candidates"):
            step.update(status="pending", attempts=0)
            p.steps = steps
            db.get(Approval, p.approval_id).status = "cancelled"
            _event(db, p, "waiting_scope", ads["reason"], now, tool=claim.tool,
                   candidates=ads["candidates"])
            return True
        step.update(status="completed", result=result)
        status, wake, message = "ready", now, "已保存证据"
        if claim.tool == "assess":
            status, wake, message = "waiting_review", max(now, _due(case, p)), "已完成初评，等待复查"
        elif claim.tool == "review":
            if result["complete"]:
                status, wake, message = "completed", None, "复查已完成，请人工判断是否结案"
                db.get(Approval, p.approval_id).status = "consumed"
            else:
                step.update(status="pending", attempts=0)
                status, wake, message = "waiting_review", now + timedelta(days=1), "数据未齐，次日复查"
        p.steps = steps
        _event(db, p, status, message, now, wake=wake, tool=claim.tool,
               **({"snapshot": result} if claim.tool == "review" else {}))
        return True


def run_once(sessions, clock=utc_now):
    from app.services.plan_evidence import run_tool

    claim = claim_step(sessions, clock)
    if not claim:
        return False
    with sessions() as db:
        p = db.get(BusinessPlan, claim.plan_id)
        now = clock()
        if not _matches(p, claim, now):
            return False
        case = _check(db, p, now, record=False)
        if not case:
            return False
        prior = {s["tool"]: s["result"] for s in p.steps if s["status"] == "completed"}
        # 首评缺报表时，沿用首次补齐后选定的归因口径。
        last = _current(p.steps)["result"]
        if claim.tool == "review" and last and last["attribution"].get("scope"):
            prior["attribution"] = last["attribution"]
        try:
            result = run_tool(db, case, claim.tool, prior, (now + SHANGHAI).date(), p.scope["days"],
                              ad_scope=_ad_scope(p))
        except Exception as exc:
            logging.warning("调查步骤 %s 读取失败 %s", claim.tool, type(exc).__name__)
            result = None
    return finish_step(sessions, claim, result, clock)


async def serve(sessions, stop):
    while not stop.is_set():
        try:
            if await asyncio.to_thread(run_once, sessions):
                continue
        except Exception as exc:
            logging.error("调查任务调度失败 %s", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except TimeoutError:
            pass
