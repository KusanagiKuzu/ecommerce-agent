"""只在京东模拟库使用。审批、日结与时钟共用同一个事务锁。"""
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import insert, select, update

from app.db.models import Investigation
from app.services.chat_evidence import ReplayAccess
from app.services.competitors import SHANGHAI
from app.services.simulated_store import STORE, CATALOG, clock, trials, comparison

COMMAND = re.compile(r"(?:分析竞品|查看竞品|提出调价方案|查看调价复盘|查看调价记录|确认关联模拟竞品 A #[0-9]{1,9}|"
                     r"(?:批准|拒绝|停止)模拟调价 #[0-9]{1,9} v[0-9]{1,6})[。？?]?")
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


def handle(db, case, text, day):
    # 仅演练第一款，历史真实候选没有可比价，不能替代真实商品的关联。
    if case.sku != CATALOG[3]:
        return "该款没有同规格、同期的已核实报价，未提出调价。"
    state = read(db, case.id)
    if text.endswith(("?", "？")) and text.startswith(("批准", "拒绝", "停止", "确认关联")):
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
    if text == "查看调价记录":
        return "\n\n".join(f"{i}. {event['receipt']}" for i, event in
                             enumerate(state.get("history", []), 1)) or summary(state)
    if text == "查看调价复盘":
        return summary(state)
    cursor = db.execute(select(clock)).one()
    if text == f"停止模拟调价 {key} v1":
        if state["status"] not in ACTIVE:
            return summary(state)
        state.update(status="已停止", stopped=str(day),
                     receipt=f"{label} v1 已人工停止。保留已结算日报，后续不再试价。")
    elif text == "提出调价方案":
        if state["status"] != "已关联":
            return summary(state)
        result = comparison(db, day, 3, case.sku, columns=("orders", "units", "sales"))
        new, old = result["current"], result["previous"]
        if (not new.get("units") or not old.get("orders") or new["orders"] >= old["orders"]
                or new["sales"] != 74 * new["units"] or day > case.date + DAY * 2):
            return "近期降幅、原价或模拟报价时效无法核实，建议维持原价。"
        state.update(status="待批准", version=1, proposed=str(day), before=74, price=72,
                     days=3, budget=900, loss_limit=800, baseline=new["orders"],
                     receipt=(f"{label} v1。真实竞品价未知，可维持 74 元。若要验证转化，"
                              "建议模拟试价 74 → 72 元，观察 3 个完整经营日。"
                              "让利上限 900 元，同销量毛利损失上限 800 元。缺报暂停，宽限 1 日。"
                              f"到期或触限恢复原价。仅本经营日有效。回复“批准模拟调价 {key} v1”"
                              f"或“拒绝模拟调价 {key} v1”。"))
        if cursor.mode == "accelerated":
            if cursor.decision:
                return "已有待处理决策，请先处理原决策。"
            db.execute(update(clock).values(decision=f"trial:{case.id}"))
    elif text in (f"批准模拟调价 {key} v1", f"拒绝模拟调价 {key} v1"):
        if state["status"] != "待批准":
            return summary(state)
        today = day if cursor.mode == "accelerated" else datetime.now(SHANGHAI).date()
        if text.startswith("拒绝"):
            state.update(status="已拒绝", receipt=f"{label} v1 已拒绝，维持原价。")
        elif state["proposed"] != str(day) or today > day + DAY:
            state.update(status="已过期", receipt=f"{label} v1 已过期，未调价。")
        else:
            effective = max(day, today) + DAY
            state.update(status="已批准", approved=str(today), effective=str(effective),
                         receipt=f"{label} v1 已批准，计划 {effective} 生效，尚未执行。如需停止，回复“停止模拟调价 {key} v1”。")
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
            apply_trial(state, day, row)
        save(db, case_id, state)


def apply_trial(state, day, row):
    start = date.fromisoformat(state["effective"])
    before, price = state["before"], state["price"]
    prefix = f"{STORE} · {state['sku']} · 模拟调价 v1，{day}。"
    if (not row or not row.get("units") or any(row.get(k) is None for k in
            ("sales", "orders", "visitors", "refunds"))):
        if state.get("gap"):
            state.update(status="已停止", receipt=prefix + "缺报超过宽限，停止试价。")
        else:
            state.update(gap=True, receipt=prefix + "缺报暂停，维持原价。")
        return
    if row["sales"] != before * row["units"]:
        state.update(status="冲突", receipt=prefix + "发现人工改价，未覆盖，转人工处理。")
        return
    if state.get("gap") or day >= start + DAY * state["days"]:
        state.update(status="已停止", receipt=prefix + "观察期中断，维持原价，请重新评估。")
        return
    # 用原销量做保守情景，不预设降价一定带来订单增长。
    spend = state.get("spent", 0) + (before - price) * row["units"]
    loss = state.get("loss", 0) + (before - price) * (row["units"] - row["refunds"])
    if spend > state["budget"] or loss > state["loss_limit"]:
        reason = "让利" if spend > state["budget"] else "毛利损失"
        state.update(status="已停止", receipt=prefix + f"预计超过{reason}上限，当日维持原价。")
        return
    row.update(sales=price * row["units"], refund_amount=price * row["refunds"],
               platform_fee=Decimal("0.05") * price * (row["units"] - row["refunds"]))
    orders = state.get("orders", 0) + row["orders"]
    complete = day == start + DAY * (state["days"] - 1)
    note = (f"对比方案前三日 {state['baseline']} 单，变化 {orders - state['baseline']:+d} 单。"
            "不能单凭前后变化认定调价效果。观察到期，下一日恢复原价。" if complete else "继续观察。")
    state.update(status="已到期" if complete else "观察中", spent=spend, loss=loss, orders=orders,
                 receipt=prefix + f"自 {start} 生效，{before} → {price} 元，累计 {orders} 单，"
                 f"让利 {spend} 元，同销量毛利损失 {loss} 元。" + note)
