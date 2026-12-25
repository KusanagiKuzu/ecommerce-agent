"""从模拟店的业务日报发现掉单，员工只能看到已入账的经营数据。"""
import re
from hashlib import sha256
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select

from app.db.models import (
    AlertTask, CaseEvent, ConversationMessage, ConversationSession, EvidenceSnapshot,
    Investigation, StoreMembership, User, utc_now,
)
from app.db.session import begin_immediate, dialect_insert
from app.services.chat_evidence import HIDDEN, ReplayAccess
from app.services import jd_dialogue, jd_market, jd_monitor, simulated_prices as prices
from app.services.simulated_store import CATALOG, STORE, clock, comparison


def sources(case, through=None):
    scope = dict(store=case.store, platform=case.platform, sku=case.sku,
                 start=(case.date - timedelta(days=5)).isoformat(), end=(through or case.date).isoformat(),
                 case_day=case.date.isoformat())
    return [dict(ref=tool, title="模拟店经营日报", history_scope=scope, evidence_tool=tool,
                 order_case_id=case.id) for tool in ("query_sales", "query_traffic", "query_alerts")]


def budget_status(state):
    if not state or state.get("action") not in ("广告预算", "券与广告组合"):
        return "本次调查未调整模拟广告预算。"
    if state.get("disputed") or state["status"] == "冲突":
        return "模拟广告预算回执有争议，需人工核实。"
    if not state.get("ledger"):
        return f"方案{state['status']}，尚无模拟广告预算调整回执。"
    note = (f"{state['restored']} 已恢复至 300 元。" if state.get("restored")
            else "尚无恢复回执。")
    return f"模拟广告日预算曾从 300 元降至 180 元，{note}实际推广费另计。"


def trial_tasks(db, username):
    if not db.info.get("jd_simulation"):
        return []
    through = db.scalar(select(clock.c.through))
    if not through:
        return []
    access = ReplayAccess(db, username)
    main = db.scalar(select(ConversationSession.id).filter_by(user_id=username).where(
        ConversationSession.metadata_json["jd_main"].as_boolean().is_(True)))
    tasks = []
    cases = select(Investigation).filter_by(owner=username, store=STORE, platform="jd",
        alert_type="orders_drop").where(Investigation.sku.in_(CATALOG),
            Investigation.status.in_(("processing", "needs_data"))).order_by(Investigation.id.desc())
    for case in db.scalars(cases):
        if not access.check_sources("", sources(case, through)):
            continue
        state = prices.read(db, case.id)
        if state and (state["owner"], state["sku"], state["case_day"]) != (username, case.sku, str(case.date)):
            continue
        cid = db.scalar(select(ConversationSession.id).filter_by(user_id=username).where(
            ConversationSession.metadata_json["order_case_id"].as_integer() == case.id))
        versions = []
        if state and state.get("version"):
            for item in (state, *reversed(state.get("archive", []))):
                view = {k: item[k] for k in ("version", "price", "before", "days", "status", "budget",
                        "loss_limit", "baseline", "orders", "spent", "loss", "effective", "restored",
                        "gap", "receipt", "proposed", "disputed", "review_no", "action", "coupon_cost", "ads_cost") if k in item}
                view["history"] = [event["receipt"] for event in item.get("history", [])]
                versions.append(view)
        tasks.append(dict(case_id=case.id, sku=case.sku, day=case.date, through=through,
                          conversation=cid, report=main, budget_status=budget_status(state),
                          linked=bool(state), can_trial=case.sku == CATALOG[3], versions=versions))
    return tasks


def progress(db, case, day):
    """保留首案日期。新增完整经营日只与前一日比较，缺报不移期。"""
    if day <= case.date:
        return ""
    result = comparison(db, day, 1, case.sku)
    prior, current = result["previous"], result["current"]
    trial = prices.read(db, case.id)
    receipt = ""
    if trial and trial.get("approved") and (
            trial.get("notice_day") == str(day) or
            (not trial.get("notice_day") and (trial.get("restored") or str(day)) >= str(day))):
        receipt = "\n\n" + prices.summary(trial)
    prefix = f"{day} 跟进（模拟） · {case.sku}，"
    gaps = [str(p["end"]) for p in (prior, current) if p["missing_or_incomplete_by_date"]]
    if gaps:
        return prefix + "、".join(gaps) + " 日报缺失或不完整，暂不判断恢复情况。" + receipt
    rate = f"{current['orders'] / current['visitors']:.2%}" if current["visitors"] else "无法计算"
    return (prefix + f"订单从 {prior['end']} 的 {prior['orders']} 单变为 {current['orders']} 单，"
            f"当日访客 {current['visitors']}，转化率 {rate}。单日变化不足以判断是否恢复。" + receipt)


def market_source(evidence):
    return dict(evidence[0], ref="query_competitor_watches", title="京东历史候选与关注",
                evidence_tool="query_competitor_watches")


def report_market(db, session, case, day, evidence, access):
    meta = session.metadata_json or {}
    source = market_source(evidence)
    if not access.check_sources(session.id, [source]):
        return
    report, versions = jd_monitor.monitor(db, case, day, source)
    seen = meta.get("market_progress", {})
    key = str(case.id)
    if not versions or seen.get(key) == versions:
        return
    if not access.check_sources(session.id, [source]):
        return
    session.metadata_json = {**meta, "market_progress": {**seen, key: versions}}
    session.updated_at = utc_now()
    db.add(ConversationMessage(conversation_id=session.id, role="assistant", content=report,
                               sources=[*evidence, source]))


def report_progress(db, owner, day):
    cases = db.scalars(select(Investigation).filter_by(
        store=STORE, platform="jd", owner=owner.username, alert_type="orders_drop").where(
        Investigation.status.in_(["processing", "needs_data"]), Investigation.date < day
    ).with_for_update()).all()
    for case in cases:
        evidence = sources(case, day)
        access = ReplayAccess(db, owner.username)
        sessions = db.scalars(select(ConversationSession).filter_by(user_id=owner.username).where(
            ConversationSession.metadata_json["jd_main"].as_boolean().is_(True)
            | (ConversationSession.metadata_json["order_case_id"].as_integer() == case.id)
        ).with_for_update()).all()
        for session in sessions:
            if not access.check_sources(session.id, evidence):
                continue
            report_market(db, session, case, day, evidence, access)
            meta = session.metadata_json or {}
            seen = meta.get("order_progress", {})
            if seen.get(str(case.id), "") >= day.isoformat():
                continue
            session.metadata_json = {**meta, "order_progress": {**seen, str(case.id): day.isoformat()}}
            session.updated_at = utc_now()
            db.add(ConversationMessage(conversation_id=session.id, role="assistant",
                                       content=progress(db, case, day), sources=evidence))
        db.flush()


def open_alerts(sessions, day):
    with sessions.begin() as db:
        begin_immediate(db)
        through = db.scalar(select(clock.c.through).with_for_update())
        if not through or day > through:
            return
        owner = db.scalar(select(User).join(StoreMembership).filter(
            StoreMembership.store == STORE, StoreMembership.platform == "jd",
            User.username == "admin", User.is_active.is_(True)))
        if not owner:
            return
        report_progress(db, owner, day)
        alerts = db.scalars(select(AlertTask).filter_by(
            store=STORE, date=day, alert_type="orders_drop", status="pending").order_by(AlertTask.id))
        for alert in alerts:
            key = dict(store=STORE, sku=alert.sku, alert_type=alert.alert_type)
            existing = db.scalar(select(Investigation).filter_by(**key).where(
                (Investigation.date == day) | Investigation.status.in_(["processing", "needs_data"])))
            if existing:
                continue
            create_case(db, key, owner, day, "alert_tasks", alert.id, alert.reason,
                        alert.severity, alert.rule_context, "AURA")


def create_case(db, key, owner, day, source, source_id, reason, severity, details, actor):
    now = utc_now()
    stmt = dialect_insert(db, Investigation).values(
        **key, date=day, platform="jd", owner=owner.username, status="processing",
        version=1, created_at=now, updated_at=now).on_conflict_do_nothing()
    case_id = db.scalar(stmt.returning(Investigation.id))
    if not case_id:
        return None
    case = db.get(Investigation, case_id)
    evidence = sources(case)
    if not ReplayAccess(db, owner.username).check_sources("", evidence):
        db.delete(case)
        db.flush()
        return None
    db.add(EvidenceSnapshot(store=STORE, investigation_id=case.id, source=source,
                            source_id=source_id, captured_at=now, severity=severity,
                            reason=reason, rule_context=details))
    db.add(CaseEvent(store=STORE, investigation_id=case.id, version=1,
                     actor=actor, status="processing", created_at=now))
    message = (f"{STORE} · {case.sku} · 截至 {day}，{reason}。"
               "已建立掉单调查。可继续查访客、转化和库存。"
               + ("也可回复“分析竞品”。" if case.sku == CATALOG[3] else ""))
    from app.services.jd_experience import recall
    prior = {"plan_sources": list(evidence), "user_id": owner.username}
    reminder = recall(db, case, prior)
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
        # 经验与本次告警分开存放，撤回原经验不影响本案证据。
        if len(prior["plan_sources"]) > len(evidence):
            db.add(ConversationMessage(conversation_id=conversation.id, role="assistant",
                                       content=reminder, sources=prior["plan_sources"], created_at=utc_now()))
    db.flush()
    return case


def requested_case(sessions, context, sku):
    if sku not in CATALOG:
        choices = jd_dialogue.product_filter(sku)
        if not choices or len(choices) != 1 or not re.fullmatch(
                r"(?:通勤|运动|轻量|真空|[黑白蓝]色?|保温杯|款|的|[0-9]+\s*(?:ml|毫升)|[ -])+", sku, re.I):
            return "请指定模拟店的完整商品款式，例如“调查 通勤-500ml-黑 掉单”。"
        sku = next(iter(choices))
    username, cid = context["user_id"], context["conversation_id"]
    with sessions.begin() as db:
        begin_immediate(db)
        day = db.scalar(select(clock.c.through).with_for_update())
        session = db.get(ConversationSession, cid)
        owner = db.scalar(select(User).filter_by(username=username, is_active=True))
        if not day or not session or session.user_id != username or not owner:
            return HIDDEN
        key = dict(store=STORE, sku=sku, alert_type="orders_drop")
        case = db.scalar(select(Investigation).filter_by(**key).where(
            (Investigation.date == day) | Investigation.status.in_(["processing", "needs_data"])))
        pinned = (session.metadata_json or {}).get("order_case_id")
        if pinned and (not case or case.id != pinned):
            return "此会话已有指定商品，请从经营汇报或新会话发起其他调查。"
        if not case:
            data = comparison(db, day, 3, sku)
            old, new = data["previous"].get("orders"), data["current"].get("orders")
            reason = ("日报不完整，需补齐" if None in (old, new) else
                      f"两期各三日订单 {old} → {new} 单" + ("，未见下降" if new >= old else ""))
            case = create_case(db, key, owner, day, "user_request", owner.id, reason,
                               "info", {"previous": old, "current": new}, username)
        if not case or not ReplayAccess(db, username).check_sources(cid, sources(case, day)):
            return HIDDEN
        if case.status not in ("processing", "needs_data"):
            return "当日调查已结束，未重复建案。"
        if not (session.metadata_json or {}).get("jd_main") and not pinned:
            session.metadata_json = {**(session.metadata_json or {}), "order_case_id": case.id, "request_thread": True}
        session.metadata_json = {**session.metadata_json, "jd_pending": {}, "jd_dialogue": {
            "case": case.id, "sku": sku, "topic": "diagnosis", "day": str(day)}}
        context["plan_sources"] = sources(case, day)
        return f"{STORE} · {sku} 已关联掉单调查 #{case.id}。可追问“继续查”或“库存如何”。"


def recent_report(db, context):
    day = db.scalar(select(clock.c.through))
    scope = dict(store=STORE, platform="jd", start=(day - timedelta(days=5)).isoformat(),
                 end=day.isoformat())
    sources = [dict(ref=tool, title="模拟店经营日报", history_scope=scope, jd_report=True,
                    evidence_tool=tool) for tool in ("query_sales", "query_traffic")]
    if not ReplayAccess(db, context["user_id"]).check_sources(context["conversation_id"], sources):
        return HIDDEN
    context["plan_sources"] = sources
    report = comparison(db, day, 3, columns=("orders", "visitors", "sales", "units"))
    old, new = report["previous"], report["current"]
    lines = [f"{STORE}，按已结束的经营日比较。"]
    for period in (old, new):
        count, expected = period["complete_sku_days"], period["expected_sku_days"]
        line = (f"{period['start']} 至 {period['end']}，商品日报覆盖 {count}/{expected}"
                f"（{count / expected:.1%}）。")
        if gaps := period["missing_or_incomplete_by_date"]:
            line += "缺报或字段不全：" + "、".join(f"{d} 缺 {n} 条" for d, n in gaps.items())
        else:
            line += (f"销售额 {period['sales']:.2f} 元，{period['orders']} 单，"
                     f"售出 {period['units']} 件，访客 {period['visitors']}。")
            if period["units"]:
                line += f"全店每件成交均价 {period['sales'] / period['units']:.2f} 元。"
        lines.append(line)
    if "orders" in old and "orders" in new:
        lead = report["largest_changes"][0]
        lines.append(f"全店订单变化 {new['orders'] - old['orders']:+d} 单，"
                     f"变化最大的商品是 {lead['sku']}，从 {lead['previous']['orders']} 单"
                     f"变为 {lead['current']['orders']} 单。")
    else:
        lines.append("缺报期间不计算全店增减，补齐后再比。")
    return "\n\n".join(lines)


def followup(sessions, context, *, direction=None):
    if not getattr(sessions, "kw", {}).get("info", {}).get("jd_simulation"):
        return None
    text = context["message"].strip()
    if match := re.fullmatch(r"(?:请|帮我)?调查(?:一下)?\s*(.+?)\s*(?:订单下降|掉单)[。！!]?", text):
        return requested_case(sessions, context, match[1].strip())
    if jd_dialogue.store_overview(text) or re.fullmatch(r"(?:请|帮我|分析一下|看看|说说)*(?:最近|近|过去)[三3]天(?:的)?"
                    r"(?:生意|经营|营业)(?:情况|状态|表现)?(?:怎么样|如何|怎样)?[？。?！!]*", text):
        with sessions() as db:
            return recent_report(db, context)
    change = jd_market.WRITE.fullmatch(text)
    market = change or jd_market.READ.fullmatch(text)
    memory = text.rstrip("？?。") in ("查看经营经验", "这个商品以前试过什么", "有什么历史经验")
    alias = {
        "用模拟竞品A做对照": "确认关联模拟竞品 A", "拟一份模拟试价方案": "提出调价方案",
        "给我一份模拟调价方案": "提出调价方案",
    }.get(text.rstrip("。"))
    if re.fullmatch(r"(?:我)?确认关联模拟竞品\s*[Aa][。！!]?", text):
        alias = "确认关联模拟竞品 A"
    elif re.search("关联模拟竞品", text) and not prices.COMMAND.fullmatch(text):
        return "未变更关联。只有明确确认模拟竞品 A 才会关联，不会调价。"
    command = alias or memory or market or prices.COMMAND.fullmatch(text)
    topic = None if command else (direction[1] if direction else jd_dialogue.local_topic(text))
    if topic in ("basket", "profit", "compare") and jd_dialogue.other_period(text):
        return "这里只比较截至调查日的三天和此前三天，未改用其他日期。"
    if topic in ("profit", "basket") and re.search("全店|整店|店铺整体", text):
        if jd_dialogue.product_filter(text) is not None:
            return "要查全店汇总还是指定商品？"
        with sessions() as db:
            report = recent_report(db, context)
            if topic == "profit" and report != HIDDEN:
                context["jd_profit_request"] = context["plan_sources"][0]["history_scope"]
            return report
    selected = jd_dialogue.product_filter(text) if not command else None
    if not command and not topic and selected is None:
        return None
    cid, username = context["conversation_id"], context["user_id"]
    with sessions.begin() as db:
        begin_immediate(db)
        db.execute(select(clock).with_for_update()).one()
        session = db.get(ConversationSession, cid, with_for_update=True)
        if not session or session.user_id != username:
            return HIDDEN if command else None
        meta = session.metadata_json or {}
        if not (meta.get("jd_main") or meta.get("order_case_id")):
            return "请先打开模拟店经营汇报或对应掉单调查。" if command else None
        query = select(Investigation).filter_by(store=STORE, platform="jd", owner=username,
                                               alert_type="orders_drop").where(
            Investigation.status.in_(["processing", "needs_data"]))
        if meta.get("order_case_id"):
            query = query.where(Investigation.id == meta["order_case_id"])
        if command:
            if token := re.search(r"#(\d+)", text):
                query = query.where(Investigation.id == int(token[1]))
            query = query.with_for_update()
        cases = db.scalars(query).all()
        access = ReplayAccess(db, username)
        if not cases:
            return "当前会话没有进行中的掉单调查。"
        if not all(access.check_sources(cid, sources(c)) for c in cases):
            return HIDDEN
        day = db.scalar(select(clock.c.through))
        if direction and context.get("jd_route_scope") != jd_dialogue.scope(meta, cases, day):
            return "等待回答期间调查范围或经营日已变化，当前对象不明确。请重新指定商品和指标。未执行操作。"
        pending = meta.get("jd_pending", {})
        write = command and (change or prices.is_decision(alias or text))
        matched = cases
        implicit = not re.search(r"#\d+", text) and not meta.get("order_case_id")
        if implicit and selected is None and len(cases) == 1 and (
                pending or meta.get("jd_dialogue", {}).get("case") not in (None, cases[0].id)):
            return "调查范围已变化，请重新指定商品。未执行操作。"
        if selected is not None:
            matched = [c for c in cases if c.sku in selected]
            if not topic:
                if not re.fullmatch(r"(?:看|先看|换成|查|就|选|说的是)?[通勤运动轻量真空黑白蓝红绿粉灰紫色款的杯毫升0-9mMlL\s-]+[？?。]?", text):
                    return "请明确要查的款式和指标，未执行任何操作。"
                if pending.get("day") == str(day) and pending.get("cases"):
                    matched = [c for c in matched if c.id in pending["cases"]]
                    topic = pending.get("topic")
                topic = topic or "diagnosis"
        elif not write and not pending and not re.search(r"#\d+", text):
            target = jd_dialogue.focus(meta, cases, day)
            if target:
                matched = [target]
        if len(matched) != 1:
            # 澄清仅保留只读方向，绝不暂存待执行的审批。
            session.metadata_json = {**meta, "jd_dialogue": {}, "jd_pending": {
                "topic": topic if topic in jd_dialogue.TOPICS or topic in ("budget", "basket", "profit") else None,
                "day": str(day), "cases": [c.id for c in matched]}}
            context["plan_sources"] = [src for c in cases for src in sources(c)]
            if not matched:
                return "指定商品与当前调查不匹配，请核对商品后再查。"
            return "有多个掉单调查，请指定商品。未执行操作。" + "、".join(c.sku for c in matched)
        case = matched[0]
        if direction and case.id == direction[0] and topic == "unavailable":
            return "本轮未取得可用的模型判断，未自动重试或执行经营操作。可继续核对已有日报或任务回执。"
        if direction and (case.id != direction[0] or topic not in jd_dialogue.TOPICS | {"unknown"}):
            return "调查对象或问题方向不明确，请说明要核对的商品和指标。未执行操作。"
        if not day or day < case.date or not access.check_sources(cid, sources(case, day)):
            return HIDDEN
        context["plan_sources"] = sources(case, day)
        previous = meta.get("jd_dialogue", {}) if jd_dialogue.focus(meta, cases, day) == case else {}
        if topic == "unknown":
            lead = f"{STORE} · {case.sku}，我没听懂这次想核对什么，未执行操作。"
            if previous.get("clarified"):
                return (lead + "先把能确认的店内变化列出来。\n\n" + jd_dialogue.basket(db, case)
                        + "\n\n你更关心少了多少人下单，还是该不该调整价格？")
            session.metadata_json = {**meta, "jd_dialogue": {
                **previous, "case": case.id, "sku": case.sku, "day": str(day), "clarified": True}}
            return lead + "你想看每单件数、核对竞品优惠，还是听下一步建议？"
        if alias:
            text = alias + (f" #{case.id}" if alias.startswith("确认关联") else "")
        if topic == "clarify":
            return "尚未执行。请在经营任务中心核对具体方案与版本，再明确批准。"
        if topic:
            session.metadata_json = {**meta, "jd_pending": {}, "jd_dialogue": {
                "case": case.id, "sku": case.sku, "topic": topic, "day": str(day)}}
        if case.sku != CATALOG[3] and (market or topic == "market" or text.rstrip("。？?") in ("分析竞品", "查看竞品")):
            return f"{STORE} · {case.sku} 暂无该款可核验的同规格候选，未关联、采集或调价。"
        if memory or topic == "experience":
            from app.services.jd_experience import recall
            return recall(db, case, context)
        if topic == "budget":
            return f"{STORE} · {case.sku} · 截至 {day}，" + budget_status(prices.read(db, case.id))
        if topic == "compare" or (topic == "explain" and previous.get("topic") == "compare"):
            if topic == "explain":
                return "我刚才没说清。店里卖的杯子有交易记录，别家杯子只有线索。你想看自己店里的，还是京东候选？"
            if re.search("自家|店里的", text):
                return "请告诉我店内商品的款式、容量和颜色，例如通勤 500ml 黑色。可以先看其中一款。"
            if re.search("京东候选|竞品", text):
                return "京东候选缺少已核实的同期销量、成交价和成本，无法计算各款变化和合计利润率。模拟报价不能替代。"
            return ("你指的是自家商品，还是京东候选？店内有多个规格，请给款式、容量和颜色。"
                    "外部候选缺少同期销量、成交价和成本，不能算出合计利润率。")
        if topic == "explain":
            return ("抱歉，刚才没讲清楚。先看自己店里这款，订单数和卖出的杯子数是两回事。\n\n"
                    + jd_dialogue.basket(db, case) + "\n\n你想继续看这款赚了多少，还是看全店生意？")
        if topic in ("basket", "profit"):
            if topic == "profit":
                scope = context["plan_sources"][0]["history_scope"]
                context["jd_profit_request"] = {**scope, "end": case.date.isoformat(),
                                                "through": str(day), "focus": session.metadata_json["jd_dialogue"]}
            return jd_dialogue.basket(db, case)
        if topic == "inventory":
            return f"{STORE} · " + jd_dialogue.inventory(db, case, context)
        if topic == "review":
            return prices.handle(db, case, "查看经营复盘", day)
        if topic == "options":
            from app.services.jd_experience import recall
            prior = recall(db, case, context)
            trial = prices.read(db, case.id)
            if trial and trial.get("version"):
                return prices.summary(trial) + "\n\n" + prior
            return jd_dialogue.options(db, case, day) + "\n\n" + prior
        if topic == "market":
            source = market_source(context["plan_sources"])
            if not access.check_sources(cid, [source]):
                return "当前没有关注商品读取权限，未发起外部请求。"
            context["plan_sources"].append(source)
            report = jd_market.report(db, case, source, brief=True)
            tracked, _ = jd_monitor.monitor(db, case, day, source)
            fingerprint = sha256((report + "\n" + tracked).encode()).hexdigest()
            repeated = previous.get("market_digest") == fingerprint
            session.metadata_json = {**session.metadata_json, "jd_dialogue": {
                **session.metadata_json["jd_dialogue"], "market_digest": fingerprint}}
            if repeated and not source.get("jd_snapshots"):
                gap = ("无法确认促销门槛、适用件数和优惠后的单件价。"
                       if re.search("优惠|券|促销|打折|满减", text) else "无法确认对方是否降价。")
                return ("竞品证据没有更新，未新采集。缺少同期、同规格的真实到手价，" + gap
                        + "模拟报价不能证明真实市场变化。\n\n" + jd_dialogue.basket(db, case)
                        + "\n\n" + jd_dialogue.options(db, case, day))
            sample = prices.handle(db, case, "分析竞品", day)
            return (f"{report}\n\n{tracked}\n\n只核对已有记录，未新采集。不能据此认定竞品导致掉单。"
                    f"\n\n模拟对照（不代表真实市场）\n\n{sample}")
        if command:
            if prices.is_decision(text) and (
                    context.get("skill") or username != "admin"):
                return "仅模拟店管理员本人可在普通对话中处理该决定。"
            if market or text.rstrip("。？?") in ("分析竞品", "查看竞品"):
                source = market_source(context["plan_sources"])
                if not access.check_sources(cid, [source]):
                    return "当前没有关注商品读取权限，未修改。可继续查访客与转化。"
                context["plan_sources"].append(source)
                if change:
                    if username != "admin" or context.get("skill"):
                        return "请由模拟店管理员本人处理关联。"
                    return jd_market.change(db, case, day, change, source)
                if text.startswith(("查看竞品复盘", "竞品价格有变化吗")):
                    return jd_monitor.monitor(db, case, day, source)[0]
                report = jd_market.report(db, case, source, only_linked=text.startswith("查看已关联"))
                if market:
                    return report
                return report + "\n\n" + prices.handle(db, case, text, day)
            return prices.handle(db, case, text, day)
        update = progress(db, case, day)
        if topic == "progress":
            return update or "本案尚无新的完整经营日，暂时无法判断是否恢复。"

        result = comparison(db, case.date, 3, case.sku)
        old, new = result["previous"], result["current"]
        prefix = (f"{STORE} · {case.sku}，{old['start']} 至 {old['end']} 对比 "
                  f"{new['start']} 至 {new['end']}。")
        if not old.get("visitors") or not new.get("visitors"):
            return prefix + "日报不完整或访客为零，暂时无法拆分。"
        prior, current = old["orders"], new["orders"]
        if current >= prior:
            return prefix + f"订单从 {prior} 单变为 {current} 单，这两期未见掉单。"
        expected = new["visitors"] * prior / old["visitors"]
        difference = abs(current - expected) - abs(expected - prior)
        driver = ("两项变化对应的差额相同" if abs(difference) < .01 else
                  ("转化率" if difference > 0 else "访客量") + "变化对应的订单差额更大")
        stock = jd_dialogue.inventory(db, case, context)
        return (prefix + f"访客从 {old['visitors']} 变为 {new['visitors']}，订单从 {prior} 变为 {current}，"
                f"转化率从 {prior / old['visitors']:.2%} 变为 {current / new['visitors']:.2%}。"
                f"按原转化率估算，新访客量对应 {expected:.1f} 单。"
                f"订单变化中，访客量对应 {expected - prior:+.1f} 单，转化率对应 {current - expected:+.1f} 单。"
                f"这是算术拆分，{driver}。{stock}"
                "仍缺同期、同规格的竞品到手价，无法认定竞品降价导致掉单。"
                + ("\n\n" + update if update else ""))
