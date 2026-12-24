"""京东模拟店的单项实验。只消费当天生成的模拟日报，不触碰平台。"""
from decimal import Decimal

COUPON = "商家券"
ADS = "广告预算"
PROPOSALS = {"提出模拟商家券方案": COUPON, "提出模拟广告预算方案": ADS}


def propose(state, action, label, key, version):
    if action == COUPON:
        terms = "每天发 20 张单件 3 元商家券，每单限一张，退款件不参与。仅按实际核销扣减成交额，到期停发"
        budget = 180
    else:
        terms = "日预算从模拟上限 300 元下调至 180 元，只计实际推广费，到期恢复原预算"
        budget = 540
    state.update(action=action, budget=budget, price=state["before"], ledger={},
                 receipt=f"{label} v{version} · 模拟{action}。保持标价 74 元，{terms}。"
                         f"观察 3 个完整经营日，总上限 {budget} 元。缺报或异常停止，不叠加其他实验。"
                         f"本经营日回复“批准模拟{action} {key} v{version}”或“拒绝模拟{action} {key} v{version}”。")


def settle(state, day, row):
    action = state["action"]
    label = f"{day} 模拟{action} v{state['version']}"
    if not row or any(row.get(k) is None or row[k] < 0 for k in
                      ("units", "orders", "sales", "refunds", "ad_spend", "refund_amount")):
        state.update(status="已停止", receipt=label + " 日报不完整，已停止，未补造核销或花费。")
        return
    if (row["sales"] != state["before"] * row["units"] or row["refunds"] > row["units"]
            or row["refund_amount"] != row["refunds"] * state["before"] or row["ad_spend"] > 300):
        state.update(status="冲突", receipt=label + " 原价、退款或原预算异常，未覆盖，请人工处理。")
        return
    if state["status"] == "已到期":
        note = "已停止发券" if action == COUPON else "已恢复模拟日预算 300 元"
        state.update(restored=str(day), receipt=state["receipt"] + f" {day} {note}。")
        return

    # 模拟核销与投放需求，保持原销量，不预设转化提升。
    if action == COUPON:
        redeemed = min(20, row["orders"] // 6, row["units"] - row["refunds"])
        cost = 3 * redeemed
        data = dict(issued=20, redeemed=redeemed)
        detail = f"发券 20 张，核销 {redeemed} 张，商家承担 {cost} 元，已从成交额扣除"
    else:
        cost = min(180, row["ad_spend"])
        data = dict(limit=180)
        detail = f"日预算 180 元，实际推广费 {cost} 元"
    total = state.get("spent", 0) + cost
    if total > state["budget"]:
        state.update(status="已停止", receipt=label + " 预计超出上限，当日未执行。")
        return
    if action == COUPON:
        row["sales"] -= cost
        row["platform_fee"] = Decimal("0.05") * (row["sales"] - row["refund_amount"])
    else:
        row["ad_spend"] = cost
    state["ledger"][str(day)] = dict(**data, cost=cost, sales=row["sales"], orders=row["orders"],
                                    units=row["units"], refunds=row["refunds"], ad_spend=row["ad_spend"])
    orders = state.get("orders", 0) + row["orders"]
    complete = len(state["ledger"]) == state["days"]
    note = (f"到期，较提案前三日变化 {orders - state['baseline']:+d} 单，不能单独认定因果。"
            if complete else "继续观察。")
    state.update(status="已到期" if complete else "观察中", orders=orders, spent=total,
                 receipt=f"{label}，{detail}。累计 {orders} 单，已用 {total}/{state['budget']} 元。{note}")
