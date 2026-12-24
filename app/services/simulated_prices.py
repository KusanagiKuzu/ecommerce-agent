"""只在京东模拟库使用。审批、日结与时钟共用同一个事务锁。"""
import re
from copy import deepcopy
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import insert, select, update

from app.db.models import Investigation, StoreDaily
from app.services import simulated_campaigns as campaigns
from app.services.chat_evidence import ReplayAccess
from app.services.competitors import SHANGHAI
from app.services.simulated_store import STORE, CATALOG, clock, trials, comparison

REVISION = r"修订模拟调价 #([0-9]{1,9}) v([0-9]{1,6}) 为([0-9]{1,4})元"
NATURAL = re.compile(
    r"(?:请)?(?:把|将)?(?:第\s*([1-9][0-9]{0,5})\s*版|v([1-9][0-9]{0,5}))\s*"
    r"(?:模拟)?(?:调价方案|试价方案)?(?:改到|改成|改为|调整为)\s*([0-9]{1,4})\s*元")
DECISION = re.compile(
    r"(?:我)?(批准|同意|拒绝|停止)\s*(?:第\s*([1-9][0-9]{0,5})\s*版|v([1-9][0-9]{0,5}))"
    r"\s*([0-9]{1,4})\s*元的?模拟(?:调价|试价)(?:方案)?")
REVIEW = re.compile(r"确认复核 #([0-9]{1,9}) v([0-9]{1,6}) 第([0-9]{1,9})次")
COMMAND = re.compile(
    r"(?:" + NATURAL.pattern + "|" + DECISION.pattern + "|" + REVIEW.pattern + "|核对结算差异|" + REVISION + r"|对比调价版本|查看调价复盘 #[0-9]{1,9} v[0-9]{1,6}|"
    r"分析竞品|查看竞品|提出调价方案|查看调价复盘|查看调价记录|确认关联模拟竞品 A #[0-9]{1,9}|"
    r"提出模拟(?:商家券|广告预算|券与广告组合)方案|查看经营复盘|"
    r"(?:批准|拒绝|停止)模拟(?:调价|商家券|广告预算|券与广告组合) #[0-9]{1,9} v[0-9]{1,6})[。？?]?")
ACTIVE = ("已批准", "观察中")
DAY = timedelta(days=1)


def read(db, case_id):
    return db.scalar(select(trials.c.state).where(trials.c.case_id == case_id))


def save(db, case_id, state):
    # 限定在单个方案的有限状态转换。保留旧回执，不能从后来的日报反推当时的决定。
    entry = {k: state[k] for k in ("status", "receipt", "orders", "spent", "loss") if k in state}
    history = state.setdefault("history", [])
    if not history or history[-1] != entry:
        history.append(entry)
    db.execute(update(trials).where(trials.c.case_id == case_id).values(state=state))


def summary(state):
    if not state:
        return "尚未关联模拟竞品。可先问“分析竞品”。"
    return state["receipt"]


def is_decision(text):
    text = text.rstrip("。？?")
    return (text.startswith(("批准", "拒绝", "停止", "确认", "修订", "提出", "核对结算差异"))
            or NATURAL.fullmatch(text) or DECISION.fullmatch(text))


def review_settlement(db, case_id, state, text, day):
    if state["status"] != "冲突" or not state.get("disputed"):
        return "暂无需要复核的日报修订。"
    rows, notes = {}, []
    campaign = bool(state.get("action"))
    for key, prior in state["ledger" if campaign else "settled"].items():
        row = db.scalar(select(StoreDaily).filter_by(store=STORE, platform="jd", sku=state["sku"],
                                                   day=date.fromisoformat(key)).with_for_update())
        if campaign:
            try:
                rows[key] = campaigns.revised_entry(state, row, prior)
            except ValueError as exc:
                return f"{key} {exc}，保留冲突，请核对原始账单。"
            changes = [f"{title}从 {prior[k]} 变为 {rows[key][k]}" for k, title in (
                ("orders", "订单数"), ("units", "件数"), ("refunds", "退款件数"),
                ("sales", "成交额"), ("ad_spend", "实际推广费")) if rows[key][k] != prior[k]]
            if changes:
                notes.append(f"{key} " + "，".join(changes) + f"。原核销 {prior['redeemed']} 张。")
            continue
        if (not row or not row.units or row.units < 0 or row.orders is None or row.orders < 0
                or row.refunds is None or not 0 <= row.refunds <= row.units
                or row.sales != state["price"] * row.units):
            return f"{key} 原日明细不全或与批准价不符，保留冲突，请人工核对。"
        rows[key] = [row.orders, row.units, row.refunds, int(row.sales)]
        if prior != rows[key]:
            changes = [f"{field}从 {a} 变为 {b}" for field, a, b in zip(
                ("订单数", "售出件数", "退款件数", "成交额（元）"), prior, rows[key]) if a != b]
            notes.append(f"{key} " + "，".join(changes) + "。")
    attempt = state.get("review_no", 0)
    version = state["version"]
    if text == "核对结算差异":
        if state.get("pending_review") != rows:
            attempt += 1
        exit_notice = "不重启实验" if campaign else "不重启试价"
        state.update(review_no=attempt, pending_review=rows,
                     receipt=("模拟结算复核。" + ("".join(notes) or "原日报已恢复。")
                              + f"仅重算已结算日，{exit_notice}。请核对后回复“确认复核 #{case_id} v{version} 第{attempt}次”。"))
    elif (text != f"确认复核 #{case_id} v{version} 第{attempt}次" or state.get("pending_review") != rows):
        return "复核版本或日报已变化，未确认。请重新核对结算差异。"
    elif campaign:
        try:
            campaigns.review_totals(state, rows, day)
        except ValueError as exc:
            return f"{exc}，未确认，保留冲突。"
        state.pop("pending_review")
    else:
        orders = sum(r[0] for r in rows.values())
        delta = state["before"] - state["price"]
        spent = sum(r[1] for r in rows.values()) * delta
        loss = sum(r[1] - r[2] for r in rows.values()) * delta
        note = "超过原审批上限，请复查成本。" if spent > state["budget"] or loss > state["loss_limit"] else ""
        state.pop("pending_review")
        state.update(status="已复核", notice_day=str(day), settled=rows, orders=orders, spent=spent, loss=loss,
                     receipt=f"{day} 模拟复核完成，已结算 {len(rows)} 日共 {orders} 单，"
                             f"让利 {spent} 元，同销量毛利损失 {loss} 元。{note}未重启试价，不推断效果。")
    if state["status"] == "已复核" and state.get("restored"):
        memory = state.setdefault("experience", {})
        memory["revision"] = memory.get("revision", 1) + 1
        memory["needs_review"] = bool(memory.get("note"))
    save(db, case_id, state)
    return summary(state)


def handle(db, case, text, day):
    # 仅演练第一款，历史真实候选没有可比价，不能替代真实商品的关联。
    if case.sku != CATALOG[3]:
        return "该款没有同规格、同期的已核实报价，未提出调价。"
    state = read(db, case.id)
    if text.endswith(("?", "？")) and is_decision(text):
        return "这是询问，未变更关联或调价决定。"
    text = text.rstrip("。？?")
    key = f"#{case.id}"
    label = f"{STORE} · {case.sku} · {key}"
    if text in ("分析竞品", "查看竞品"):
        return (f"{label}。真实价格未核实。以下为模拟样本，单件无券。"
                f"候选 A 同款 500ml 黑，{case.date - DAY * 3} 为 76 元，{case.date} 为 71 元。"
                "候选 B 为 350ml，满两件优惠，不可比。同期变化不能证明因果。"
                + ("已关联 A。" + summary(state) if state else
                   f"仅作线索。如已核对，请回复“确认关联模拟竞品 A {key}”。"))
    if text == f"确认关联模拟竞品 A {key}":
        if not state:
            state = dict(status="已关联", owner=case.owner, sku=case.sku, candidate="A",
                         linked=day.isoformat(), case_day=case.date.isoformat(),
                         receipt=f"{label} 已关联模拟竞品 A。尚未调价。可回复“提出调价方案”。")
            db.execute(insert(trials).values(case_id=case.id, state=state))
        return summary(state)
    if not state:
        return summary(state)
    if (state["owner"], state["sku"], state["case_day"]) != (case.owner, case.sku, case.date.isoformat()):
        return "调查对象已变化，暂停处理。"
    version = state.get("version", 1)
    action = state.get("action", "调价")
    requested = campaigns.PROPOSALS.get(text)
    if action != "调价" and (NATURAL.fullmatch(text) or DECISION.fullmatch(text)):
        return "当前为模拟" + action + "方案，与调价指令不匹配，未执行。"
    if match := NATURAL.fullmatch(text):
        text = f"修订模拟调价 {key} v{match[1] or match[2]} 为{match[3]}元"
    if match := DECISION.fullmatch(text):
        if (match[2] or match[3]) != str(version) or str(state.get("price")) != match[4]:
            return "方案版本或金额不匹配，未执行。请核对任务中心的当前方案。"
        verb = "批准" if match[1] == "同意" else match[1]
        text = f"{verb}模拟调价 {key} v{version}"
    if text == "核对结算差异" or REVIEW.fullmatch(text):
        return review_settlement(db, case.id, state, text, day)
    options = [*state.get("archive", []), state]
    if text == "对比调价版本":
        if not state.get("version"):
            return "尚未提出调价方案。"
        lines = [f"{label} · 版本复盘（模拟）"]
        for item in options:
            if item.get("action"):
                lines.append(f"v{item['version']} · 模拟{item['action']} · {item['status']} · 已用 {item.get('spent', 0)} 元")
                continue
            totals = (f"累计 {item['orders']} 单，让利 {item['spent']} 元" if "orders" in item
                      else "无已结算试价日")
            lines.append(f"v{item['version']} · {item['price']} 元 · {item['status']} · {totals}")
        return "\n\n".join(lines) + "。未执行版本不能作为效果对照。"
    if text.startswith("查看调价复盘 #"):
        for item in options:
            if text == f"查看调价复盘 {key} v{item.get('version')}":
                return summary(item)
        return "找不到该方案版本。"
    if text == "查看调价记录":
        return "\n\n".join(f"{i}. {event['receipt']}" for i, event in
                             enumerate((e for item in options for e in item.get("history", [])), 1)) or summary(state)
    if text == "查看经营复盘" and not state.get("action") and state.get("restored"):
        from app.services.jd_experience import render_review, review_facts
        facts = review_facts(db, case, state)
        if facts:
            return render_review(facts)
        if state["status"] == "已到期":
            return "该经验已撤回或原始日报无法核对，未引用旧结论。可查看调价记录核对原回执。"
    if text in ("查看调价复盘", "查看经营复盘"):
        return summary(state)
    cursor = db.execute(select(clock)).one()
    if text == f"停止模拟{action} {key} v{version}":
        if state["status"] not in ACTIVE:
            return summary(state)
        state.update(status="已停止", stopped=str(day),
                     receipt=f"{label} v{version} 已人工停止。保留已结算日报，后续不再执行该实验。")
    elif requested or text == "提出调价方案" or re.fullmatch(REVISION, text):
        revision = re.fullmatch(REVISION, text)
        price = 72
        if revision:
            if (action != "调价" or revision[1] != str(case.id) or revision[2] != str(version)
                    or state["status"] not in ("待批准", "已拒绝")):
                return "只能修订当前待批准或已拒绝的版本，未修改。"
            price = int(revision[3])
            if not 1 <= price < state["before"] or price == state["price"]:
                return "请选择不同于当前方案且低于原价的正整数价格。"
        elif state["status"] not in ("已关联", "已拒绝"):
            return summary(state)
        result = comparison(db, day, 3, case.sku, columns=("orders", "units", "sales"))
        new, old = result["current"], result["previous"]
        if (not new.get("units") or not old.get("orders") or new["orders"] >= old["orders"]
                or new["sales"] != 74 * new["units"] or day > case.date + DAY * 2):
            return "近期降幅、原价或模拟报价时效无法核实，建议维持原价。"
        if price < 72:
            return "本次模拟只支持 72 或 73 元，未修改。"
        if state.get("version"):
            prior = deepcopy(state)
            archive = prior.pop("archive", [])
            if prior["status"] == "待批准":
                prior.update(status="已替代", receipt=f"{label} v{version} 已替代，未执行。")
            state["archive"] = [*archive, prior]
            state["history"] = []
            state.pop("action", None)
            state.pop("ledger", None)
            version += 1
        state.update(status="待批准", version=version, proposed=str(day), before=74, price=price,
                     days=3, budget=900, loss_limit=800, baseline=new["orders"],
                     receipt=(f"{label} v{version}。真实竞品价未知，可维持 74 元。若要验证转化，"
                              f"建议模拟试价 74 → {price} 元，观察 3 个完整经营日。"
                              "让利上限 900 元，同销量毛利损失上限 800 元。缺报暂停，宽限 1 日。"
                              f"到期或触限恢复原价。仅本经营日有效。回复“批准模拟调价 {key} v{version}”"
                              f"或“拒绝模拟调价 {key} v{version}”。也可回复“修订模拟调价 {key} v{version} 为{73 if price != 73 else 72}元”。"))
        if requested:
            campaigns.propose(state, requested, label, key, version)
        if cursor.mode == "accelerated":
            if cursor.decision and cursor.decision != f"trial:{case.id}":
                return "已有待处理决策，请先处理原决策。"
            db.execute(update(clock).values(decision=f"trial:{case.id}"))
    elif text in (f"批准模拟{action} {key} v{version}", f"拒绝模拟{action} {key} v{version}"):
        if state["status"] != "待批准":
            return summary(state)
        today = day if cursor.mode == "accelerated" else datetime.now(SHANGHAI).date()
        if text.startswith("拒绝"):
            state.update(status="已拒绝", receipt=f"{label} v{version} 已拒绝，维持原价。")
        elif state["proposed"] != str(day) or today > day + DAY:
            state.update(status="已过期", receipt=f"{label} v{version} 已过期，未调价。")
        else:
            effective = max(day, today) + DAY
            state.update(status="已批准", approved=str(today), effective=str(effective),
                         receipt=f"{label} v{version} 已批准，模拟{action}计划 {effective} 生效，尚未执行。如需停止，回复“停止模拟{action} {key} v{version}”。")
        db.execute(update(clock).where(clock.c.decision == f"trial:{case.id}").values(decision=None))
    else:
        return "调查编号或方案版本不匹配，未执行。"
    save(db, case.id, state)
    return summary(state)


def authorized(db, case_id, state, day):
    from app.services.order_investigations import sources
    case = db.get(Investigation, case_id)
    owner = state["owner"]
    return (case is not None and case.status in ("processing", "needs_data")
            and case.store == STORE and case.platform == "jd" and case.alert_type == "orders_drop"
            and case.sku == state["sku"] and case.owner == owner and str(case.date) == state["case_day"]
            and ReplayAccess(db, owner).check_sources("", sources(case, day)))


def still_waiting(db, cursor):
    """撤权或结案使待批方案失效。保留其他决策点，不代替审批。"""
    match = re.fullmatch(r"trial:([0-9]+)", cursor.decision or "")
    if not match:
        return bool(cursor.decision)
    case_id = int(match[1])
    state = read(db, case_id)
    if not state or state["status"] != "待批准":
        return True
    if authorized(db, case_id, state, cursor.through):
        return True
    state.update(status="已取消", receipt="调查已关闭或权限变化，待批方案已取消，未试价。")
    save(db, case_id, state)
    db.execute(update(clock).where(clock.c.decision == cursor.decision).values(decision=None))
    return False


def settle_day(db, day, rows):
    for case_id, state in db.execute(select(trials)).all():
        if state["status"] == "待批准" and day > date.fromisoformat(state["proposed"]):
            state.update(status="已过期", receipt="模拟方案已过期，未执行调价。")
            save(db, case_id, state)
            continue
        if state.get("action"):
            if state["status"] not in (*ACTIVE, "已到期", "已复核") or day < date.fromisoformat(state["effective"]):
                continue
            if state["status"] in ACTIVE and not authorized(db, case_id, state, day):
                state.update(status="已停止", receipt="调查状态或权限变化，停止模拟实验。")
            elif changed := changed_campaign_day(db, state):
                state.update(status="冲突", disputed=changed, notice_day=str(day), receipt=f"{changed} 已结算日报变化，停止模拟实验，请核对原始账单。可回复“核对结算差异”。")
            elif state["status"] != "已复核" and not state.get("restored"):
                campaigns.settle(state, day, next((r for r in rows if r["sku"] == state["sku"]), None))
            else:
                continue
            save(db, case_id, state)
            continue
        if state["status"] in (*ACTIVE, "已到期", "已复核") and state.get("settled"):
            changed = changed_day(db, state)
            if changed:
                state.update(status="冲突", notice_day=str(day), disputed=changed, receipt=f"{changed} 已结算日报缺失或修订，原复盘暂停采信。"
                             "请人工核对订单、销量、退款与成交额，保留原回执，不再自动试价。可回复“核对结算差异”。")
                save(db, case_id, state)
                continue
        if state["status"] == "已到期" and not state.get("restored"):
            row = next((r for r in rows if r["sku"] == state["sku"]), None)
            if not row or not row.get("units") or row["sales"] != state["before"] * row["units"]:
                state.update(status="冲突", receipt=state["receipt"] + " 当前价格异常，请人工核查。")
            else:
                state.update(restored=str(day), receipt=state["receipt"] +
                             f" 已核实 {day} 恢复 {state['before']} 元。")
            save(db, case_id, state)
            continue
        if state["status"] not in ACTIVE or day < date.fromisoformat(state["effective"]):
            continue
        row = next((r for r in rows if r["sku"] == state["sku"]), None)
        if not authorized(db, case_id, state, day):
            state.update(status="已停止", receipt="调查状态或权限变化，停止模拟试价。")
        else:
            if state.get("gap"):
                recover_gap(db, state, day)
                save(db, case_id, state)
            if state["status"] in ACTIVE:
                apply_trial(state, day, row)
            elif state["status"] == "已到期" and row and row.get("units"):
                if row["sales"] == state["before"] * row["units"]:
                    state.update(restored=str(day), receipt=state["receipt"] +
                                 f" 已核实 {day} 恢复 {state['before']} 元。")
                else:
                    state.update(status="冲突", receipt=state["receipt"] + " 当前价格异常，请人工核查。")
        save(db, case_id, state)


def changed_campaign_day(db, state):
    for key, expected in state["ledger"].items():
        row = db.scalar(select(StoreDaily).filter_by(store=STORE, platform="jd", sku=state["sku"],
                                                   day=date.fromisoformat(key)))
        if (not row or any(getattr(row, k) != expected[k] for k in ("orders", "units", "refunds", "sales"))
                or row.ad_spend != Decimal(str(expected["ad_spend"]))
                or row.refund_amount != state["before"] * expected["refunds"]):
            return key
    return None


def changed_day(db, state):
    # 最多三个经营日。核对实际入账的指标，保留审批时的版本和原始回执。
    for key, expected in state["settled"].items():
        row = db.scalar(select(StoreDaily).filter_by(store=STORE, platform="jd", sku=state["sku"],
                                                   day=date.fromisoformat(key)))
        if not row or [row.orders, row.units, row.refunds, row.sales] != expected:
            return key
    return None


def recover_gap(db, state, day):
    """只用已补齐的原经营日明细，既不补造销量，也不改写已结算价格。"""
    missing = date.fromisoformat(state["gap"])
    row = db.scalar(select(StoreDaily).filter_by(store=STORE, platform="jd", sku=state["sku"], day=missing))
    if (day != missing + DAY or not row or not row.units or row.units < 0 or row.sales is None
            or row.orders is None or row.orders < 0 or row.visitors is None or row.visitors < 0
            or row.refunds is None or not 0 <= row.refunds <= row.units):
        state.update(status="已停止", receipt=f"{missing} 缺报超过宽限，停止试价。")
        return
    if row.sales != state["price"] * row.units:
        state.update(status="冲突", receipt=f"{missing} 补报成交价与批准价不符，停止试价，保留原始记录。")
        return
    state.pop("gap")
    account_day(state, missing, row.units, row.refunds, row.orders, backfill=True)


def account_day(state, day, units, refunds, day_orders, *, backfill=False):
    before, price = state["before"], state["price"]
    start = date.fromisoformat(state["effective"])
    prefix = f"{STORE} · {state['sku']} · 模拟调价 v{state['version']}，{day}。"
    spend = state.get("spent", 0) + (before - price) * units
    loss = state.get("loss", 0) + (before - price) * (units - refunds)
    orders = state.get("orders", 0) + day_orders
    if backfill:
        prefix += "已核实原日补报。"
    if spend > state["budget"] or loss > state["loss_limit"]:
        reason = "让利" if spend > state["budget"] else "毛利损失"
        if backfill:
            state.update(status="已停止", spent=spend, loss=loss, orders=orders,
                         receipt=prefix + f"实际超过{reason}上限，停止试价，请人工核查。")
        else:
            state.update(status="已停止", receipt=prefix + f"预计超过{reason}上限，当日维持原价。")
        return False
    state.setdefault("settled", {})[str(day)] = [day_orders, units, refunds, price * units]
    complete = day == start + DAY * (state["days"] - 1)
    note = (f"对比方案前三日 {state['baseline']} 单，变化 {orders - state['baseline']:+d} 单。"
            "不能单凭前后变化认定调价效果。观察到期，下一日恢复原价。" if complete else "继续观察。")
    state.update(status="已到期" if complete else "观察中", spent=spend, loss=loss, orders=orders,
                 receipt=prefix + f"自 {start} 生效，{before} → {price} 元，累计 {orders} 单，"
                 f"让利 {spend} 元，同销量毛利损失 {loss} 元。" + note)
    return True


def apply_trial(state, day, row):
    start = date.fromisoformat(state["effective"])
    before, price = state["before"], state["price"]
    prefix = f"{STORE} · {state['sku']} · 模拟调价 v{state['version']}，{day}。"
    if (not row or not row.get("units") or any(row.get(k) is None for k in
            ("sales", "orders", "visitors", "refunds"))):
        if state.get("gap"):
            state.update(status="已停止", receipt=prefix + "缺报超过宽限，停止试价。")
        else:
            state.update(gap=str(day), receipt=prefix + "缺报暂停，等待核实当日成交价，宽限一日。")
        return
    if (row["units"] < 0 or row["orders"] < 0 or row["visitors"] < 0
            or not 0 <= row["refunds"] <= row["units"]):
        state.update(status="冲突", receipt=prefix + "日报数值异常，未调价，请人工核查。")
        return
    if row["sales"] != before * row["units"]:
        state.update(status="冲突", receipt=prefix + "发现人工改价，未覆盖，转人工处理。")
        return
    if state.get("gap") or day >= start + DAY * state["days"]:
        state.update(status="已停止", receipt=prefix + "观察期中断，维持原价，请重新评估。")
        return
    # 用原销量做保守情景，不预设降价一定带来订单增长。
    if account_day(state, day, row["units"], row["refunds"], row["orders"]):
        row.update(sales=price * row["units"], refund_amount=price * row["refunds"],
                   platform_fee=Decimal("0.05") * price * (row["units"] - row["refunds"]))
