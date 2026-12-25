"""京东模拟店复盘笔记。事实与审批来自原单，人工判断不参与执行。"""
from datetime import date
from fastapi import HTTPException
from sqlalchemy import select, update

from app.db.models import Investigation, utc_now
from app.db.session import begin_immediate
from app.services.chat_evidence import ReplayAccess
from app.services.simulated_store import STORE, clock, trials, comparison
from app.services import simulated_prices as prices


def confirmed(state):
    return (state.get("status") in ("已到期", "已复核") and state.get("restored")
            and len(state.get("ledger") or state.get("settled") or {}) == state.get("days"))


def current(db, case, state, username):
    if not state or case is None or not confirmed(state):
        return None
    if (case.owner != username or case.platform != "jd" or case.store != STORE
            or case.alert_type != "orders_drop" or state["owner"] != username
            or case.sku != state["sku"] or str(case.date) != state["case_day"]):
        return None
    memory = state.get("experience", {})
    if memory.get("withdrawn"):
        return None
    changed = prices.changed_campaign_day if state.get("action") else prices.changed_day
    baseline = comparison(db, date.fromisoformat(state["proposed"]), state["days"], case.sku, columns=("orders",))
    if changed(db, state) or baseline["current"].get("orders") != state["baseline"]:
        return None
    action = state.get("action") or f"试价 {state['price']} 元"
    return dict(case_id=case.id, sku=case.sku, store=case.store, version=state["version"],
                revision=memory.get("revision", 1), note=memory.get("note", ""),
                needs_review=memory.get("needs_review", False), updated=memory.get("updated"), action=action, approved=state["approved"],
                effective=state["effective"], restored=state["restored"], baseline=state["baseline"],
                orders=state["orders"], spent=state["spent"])


def review_facts(db, case, state):
    """只从原日报和执行记录重建试价复盘。模型意见不能补齐外部证据。"""
    item = current(db, case, state, case.owner)
    if not item or state.get("action"):
        return None
    periods = comparison(db, date.fromisoformat(state["proposed"]), 3, case.sku)
    prior = periods["previous"].get("orders")
    if prior is None:
        return None
    return {"模拟": True, "原三日订单": prior, "掉单后三日订单": item["baseline"],
            "观察三日订单": item["orders"], "获批价": state["price"], "恢复价": state["before"],
            "让利元": item["spent"], "同期竞品价格": "缺失"}


def render_review(data, *, checked=False):
    # 输出固定事实字段，模型自由文本和外部资料不得作为因果证据或平台指令。
    before, baseline, after = (data[k] for k in ("原三日订单", "掉单后三日订单", "观察三日订单"))
    return (("依据模拟店原回执，仅列出有记录的事实。" if checked else "")
            + f"模拟经营复盘。三期订单 {before} → {baseline} → {after} 单，观察期较提案前三日变化 "
            f"{after - baseline:+d} 单。获批 {data['获批价']} 元，让利 {data['让利元']} 元，"
            f"已恢复 {data['恢复价']} 元。缺少同期可比竞品报价，不能认定竞品降价。"
            "自家试价时间不能说明竞品何时调价。前后变化不证明试价效果。")


def entries(db, username, sku=None):
    if not db.info.get("jd_simulation"):
        return []
    from app.services.order_investigations import sources
    access = ReplayAccess(db, username)
    result = []
    query = select(Investigation, trials.c.state).join(trials, trials.c.case_id == Investigation.id).filter(
        Investigation.owner == username, Investigation.store == STORE, Investigation.platform == "jd")
    if sku:
        query = query.where(Investigation.sku == sku)
    for case, state in db.execute(query.order_by(Investigation.id.desc())):
        if not confirmed(state):
            continue
        evidence = sources(case, date.fromisoformat(state["restored"]))
        if not access.check_sources("", evidence):
            continue
        item = current(db, case, state, username)
        if item:
            result.append((item, evidence))
    return result


def comparison_proof(db, username, cid):
    """无参模拟对照工具只能读取唯一、仍有效且属于当前调查的试价复盘。"""
    from app.db.models import ConversationSession
    session = db.get(ConversationSession, cid)
    if not session or session.user_id != username:
        return []
    meta = session.metadata_json or {}
    if not (meta.get("jd_main") or meta.get("order_case_id")) or meta.get("jd_pending"):
        return []
    rows = entries(db, username)
    if len(rows) != 1:
        return []
    item, evidence = rows[0]
    if item["needs_review"] or not item["action"].startswith("试价 "):
        return []
    from app.services.jd_dialogue import focus
    cases = db.scalars(select(Investigation).filter_by(owner=username, platform="jd", store=STORE,
        alert_type="orders_drop").where(Investigation.status.in_(("processing", "needs_data")))).all()
    selected = meta.get("order_case_id")
    if not selected:
        target = focus(meta, cases, db.scalar(select(clock.c.through)))
        selected = target.id if target else cases[0].id if len(cases) == 1 else None
    if selected != item["case_id"] or not any(c.id == selected for c in cases):
        return []
    ref = [item["case_id"], item["version"], item["revision"]]
    return [dict(src, experience_ref=ref) for src in evidence]


def change(db, username, case_id, version, revision, note):
    if not db.info.get("jd_simulation"):
        raise HTTPException(404, "未找到经营经验")
    begin_immediate(db)
    db.execute(select(clock).with_for_update()).first()
    state = db.scalar(select(trials.c.state).filter_by(case_id=case_id).with_for_update())
    case = db.get(Investigation, case_id)
    from app.services.order_investigations import sources
    if (not state or not case or case.owner != username or state.get("owner") != username
            or case.store != STORE or case.sku != state["sku"] or str(case.date) != state["case_day"]
            or case.platform != "jd" or not state.get("restored")
            or not ReplayAccess(db, username).check_sources("", sources(case, date.fromisoformat(state["restored"])))):
        raise HTTPException(404, "未找到经营经验")
    old = state.get("experience", {})
    if (old.get("withdrawn") or state["version"] != version or old.get("revision", 1) != revision
            or (note is not None and not current(db, case, state, username))):
        raise HTTPException(409, "原始记录或经验已变化，请刷新后核对")
    if note is not None and (not note.strip() or len(note) > 240):
        raise HTTPException(422, "请输入 1 至 240 字复盘意见")
    state["experience"] = dict(revision=revision + 1, updated=utc_now().isoformat(),
                               withdrawn=note is None, note=note.strip() if note else "")
    db.execute(update(trials).filter_by(case_id=case_id).values(state=state))
    db.commit()
    return {"revision": revision + 1, "withdrawn": note is None}


def recall(db, case, context):
    rows = [(item, proof) for item, proof in entries(db, context["user_id"], case.sku) if not item["needs_review"]]
    if not rows:
        return "本店此商品暂无可引用的已完成复盘。"
    lines = [f"{STORE} · {case.sku} · 经营经验（模拟）。仅作历史参考，不自动调整经营策略。"]
    for item, evidence in rows[:5]:
        ref = [item["case_id"], item["version"], item["revision"]]
        context["plan_sources"].extend(dict(src, experience_ref=ref) for src in evidence)
        lines.append(f"调查 #{item['case_id']} v{item['version']}，{item['approved']} 批准{item['action']}，"
                     f"{item['effective']} 生效，{item['restored']} 已退出。前三日 {item['baseline']} 单，"
                     f"观察期 {item['orders']} 单，投入 {item['spent']} 元。不能据此认定因果。"
                     + ("人工复盘意见已更新，可在经营任务中心查看。" if item["note"] else ""))
    if case.id != rows[0][0]["case_id"]:
        item = rows[0][0]
        delta = item["orders"] - item["baseline"]
        if delta <= 0:
            tip = "当时订单没有增加，建议先排除缺货、引流和活动差异，再考虑重试。"
        else:
            tip = "当时订单增加，但不能排除流量和活动差异，建议先核对可比性，不直接扩大投入。"
        lines.append(f"上次{item['action']}较提案前三日变化 {delta:+d} 单。{tip}")
    return "\n\n".join(lines)
