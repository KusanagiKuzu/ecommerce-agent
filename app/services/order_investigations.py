"""从模拟店的业务日报发现掉单，员工只能看到已入账的经营数据。"""
import re
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select

from app.db.models import (
    AlertTask, CaseEvent, ConversationMessage, ConversationSession, EvidenceSnapshot,
    Investigation, StoreMembership, User, utc_now,
)
from app.db.session import begin_immediate, dialect_insert
from app.services.chat_evidence import HIDDEN, ReplayAccess
from app.services.simulated_store import STORE, clock, comparison


def sources(case):
    scope = dict(store=case.store, platform=case.platform, sku=case.sku,
                 start=(case.date - timedelta(days=5)).isoformat(), end=case.date.isoformat())
    return [dict(ref=tool, title="模拟店经营日报", history_scope=scope, evidence_tool=tool,
                 order_case_id=case.id) for tool in ("query_sales", "query_traffic", "query_alerts")]


def open_alerts(sessions, day):
    with sessions.begin() as db:
        begin_immediate(db)
        db.execute(select(clock).with_for_update()).one()
        owner = db.scalar(select(User).join(StoreMembership).filter(
            StoreMembership.store == STORE, StoreMembership.platform == "jd",
            User.username == "admin", User.is_active.is_(True)))
        if not owner:
            return
        alerts = db.scalars(select(AlertTask).filter_by(
            store=STORE, date=day, alert_type="orders_drop", status="pending").order_by(AlertTask.id))
        for alert in alerts:
            key = dict(store=STORE, sku=alert.sku, alert_type=alert.alert_type)
            existing = db.scalar(select(Investigation).filter_by(**key).where(
                (Investigation.date == day) | Investigation.status.in_(["processing", "needs_data"])))
            if existing:
                continue
            now = utc_now()
            stmt = dialect_insert(db, Investigation).values(
                **key, date=day, platform="jd", owner=owner.username, status="processing",
                version=1, created_at=now, updated_at=now).on_conflict_do_nothing()
            case_id = db.scalar(stmt.returning(Investigation.id))
            if not case_id:
                continue
            case = db.get(Investigation, case_id)
            evidence = sources(case)
            if not ReplayAccess(db, owner.username).check_sources("", evidence):
                db.delete(case)
                db.flush()
                continue
            db.add(EvidenceSnapshot(store=STORE, investigation_id=case.id, source="alert_tasks",
                                    source_id=alert.id, captured_at=now, severity=alert.severity,
                                    reason=alert.reason, rule_context=alert.rule_context))
            db.add(CaseEvent(store=STORE, investigation_id=case.id, version=1,
                             actor="AURA", status="processing", created_at=now))
            message = (f"{STORE} · {case.sku} · 截至 {day}，{alert.reason}。"
                       "已建立掉单调查。原因尚未核实，可继续查访客和转化。")
            for kind, title in (("main", "模拟店经营汇报"), ("case", "掉单调查 · " + case.sku)):
                conversation = None
                if kind == "main":
                    conversation = db.scalar(select(ConversationSession).filter_by(
                        user_id=owner.username).where(ConversationSession.metadata_json["jd_main"].as_boolean().is_(True)))
                if not conversation:
                    conversation = ConversationSession(id=str(uuid4()), user_id=owner.username, title=title,
                        metadata_json={"jd_main": True} if kind == "main" else {"order_case_id": case.id})
                    db.add(conversation)
                    db.flush()
                conversation.updated_at = now
                db.add(ConversationMessage(conversation_id=conversation.id, role="assistant",
                                           content=message, sources=evidence, created_at=now))
            db.flush()


def followup(sessions, context):
    if not getattr(sessions, "kw", {}).get("info", {}).get("jd_simulation"):
        return None
    text = context["message"]
    if not re.search(r"继续查|接着查|原因不明|为什么掉单|订单为什么|掉单原因|查一下原因", text):
        return None
    cid, username = context["conversation_id"], context["user_id"]
    with sessions() as db:
        session = db.get(ConversationSession, cid)
        if not session or session.user_id != username:
            return None
        meta = session.metadata_json or {}
        if not (meta.get("jd_main") or meta.get("order_case_id")):
            return None
        query = select(Investigation).filter_by(store=STORE, platform="jd", owner=username,
                                               alert_type="orders_drop").where(
            Investigation.status.in_(["processing", "needs_data"]))
        if meta.get("order_case_id"):
            query = query.where(Investigation.id == meta["order_case_id"])
        cases = db.scalars(query).all()
        access = ReplayAccess(db, username)
        if not cases or not all(access.check_sources(cid, sources(c)) for c in cases):
            return HIDDEN
        matched = [c for c in cases if c.sku in text]
        if len(matched or cases) != 1:
            return "有多个掉单调查，请在追问中指定商品。" + "、".join(c.sku for c in cases)
        case = (matched or cases)[0]
        context["plan_sources"] = sources(case)
        result = comparison(db, case.date, 3, case.sku)
        old, new = result["previous"], result["current"]
        prefix = (f"{STORE} · {case.sku}，{old['start']} 至 {old['end']} 对比 "
                  f"{new['start']} 至 {new['end']}。")
        if not old.get("visitors") or not new.get("visitors"):
            return prefix + "日报不完整或访客为零，暂时无法拆分。"
        prior, current = old["orders"], new["orders"]
        expected = new["visitors"] * prior / old["visitors"]
        return (prefix + f"访客从 {old['visitors']} 变为 {new['visitors']}，订单从 {prior} 变为 {current}，"
                f"转化率从 {prior / old['visitors']:.2%} 变为 {current / new['visitors']:.2%}。"
                f"按原转化率估算，新访客量对应 {expected:.1f} 单。"
                f"订单变化中，访客量对应 {expected - prior:+.1f} 单，转化率对应 {current - expected:+.1f} 单。"
                "这是算术拆分。仍缺同期、同规格的竞品到手价，无法认定竞品降价导致掉单。")
