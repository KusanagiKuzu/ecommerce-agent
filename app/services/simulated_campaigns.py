"""京东模拟店经营实验。只消费当天生成的模拟日报，不触碰平台。"""
from decimal import Decimal

COUPON = "商家券"
ADS = "广告预算"
BOTH = "券与广告组合"
PROPOSALS = {f"提出模拟{action}方案": action for action in (COUPON, ADS, BOTH)}


def propose(state, action, label, key, version):
    coupon = "每天发 20 张单件 3 元商家券，每单限一张，退款件不参与。仅按实际核销扣减成交额，到期停发"
    ads = "日预算从模拟上限 300 元下调至 180 元，只计实际推广费，到期恢复原预算"
    terms, budget = {
        COUPON: (coupon, 180),
        ADS: (ads, 540),
        BOTH: (coupon + "。" + ads + "。券上限 180 元，推广上限 540 元，不互相挪用，只评估组合效果", 720),
    }[action]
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
        note = {COUPON: "已停止发券", ADS: "已恢复模拟日预算 300 元",
                BOTH: "已停止发券，已恢复模拟日预算 300 元"}[action]
        state.update(restored=str(day), receipt=state["receipt"] + f" {day} {note}。")
        return

    # 模拟核销与投放需求，保持原销量，不预设转化提升。
    with_coupon, with_ads = action in (COUPON, BOTH), action in (ADS, BOTH)
    redeemed = min(20, row["orders"] // 6, row["units"] - row["refunds"]) if with_coupon else 0
    discount = 3 * redeemed
    spend = min(180, row["ad_spend"]) if with_ads else 0
    coupons = state.get("coupon_cost", 0) + discount
    ads = state.get("ads_cost", 0) + spend
    total = coupons + ads
    if coupons > 180 or ads > 540 or total > state["budget"]:
        state.update(status="已停止", receipt=label + " 预计超出上限，当日未执行。")
        return
    details = []
    if with_coupon:
        row["sales"] -= discount
        row["platform_fee"] = Decimal("0.05") * (row["sales"] - row["refund_amount"])
        details.append(f"发券 20 张，核销 {redeemed} 张，商家承担 {discount} 元，已从成交额扣除")
    if with_ads:
        row["ad_spend"] = spend
        details.append(f"日预算 180 元，实际推广费 {spend} 元")
    if action == BOTH:
        details.append(f"累计商家券 {coupons} 元，推广费 {ads} 元。仅评估组合效果，不对单项归因")
    detail = "。".join(details)
    state.update(coupon_cost=coupons, ads_cost=ads)
    state["ledger"][str(day)] = dict(issued=20 if with_coupon else 0, redeemed=redeemed,
                                    discount=discount, cost=discount + spend, sales=row["sales"],
                                    orders=row["orders"], units=row["units"], refunds=row["refunds"],
                                    ad_spend=row["ad_spend"])
    orders = state.get("orders", 0) + row["orders"]
    complete = len(state["ledger"]) == state["days"]
    note = (f"到期，较提案前三日变化 {orders - state['baseline']:+d} 单，不能单独认定因果。"
            if complete else "继续观察。")
    state.update(status="已到期" if complete else "观察中", orders=orders, spent=total,
                 receipt=f"{label}，{detail}。累计 {orders} 单，已用 {total}/{state['budget']} 元。{note}")


def revised_entry(state, row, original):
    """用原核销凭据核对更正日报，禁止从成交差额倒推用券张数。"""
    coupon, ads = state["action"] in (COUPON, BOTH), state["action"] in (ADS, BOTH)
    if not row or any(x is None or x < 0 for x in (
            row.orders, row.units, row.refunds, row.sales, row.ad_spend, row.refund_amount)):
        raise ValueError("原日明细缺失或异常")
    redeemed = original["redeemed"]
    if (original["issued"] != (20 if coupon else 0) or not 0 <= redeemed <= original["issued"]
            or row.refunds > row.units or redeemed > min(row.orders, row.units - row.refunds)
            or original["discount"] != 3 * redeemed or row.sales != state["before"] * row.units - 3 * redeemed
            or row.refund_amount != state["before"] * row.refunds):
        raise ValueError("与原核销张数、标价或退款金额不符")
    if row.ad_spend > (180 if ads else 300):
        raise ValueError("实际推广费超过原日预算")
    spend = row.ad_spend if ads else Decimal(0)
    return dict(original, orders=row.orders, units=row.units, refunds=row.refunds, sales=int(row.sales),
                ad_spend=float(row.ad_spend), cost=float(original["discount"] + spend))


def review_totals(state, rows, day):
    coupons = sum(r["discount"] for r in rows.values())
    ads = (sum(Decimal(str(r["ad_spend"])) for r in rows.values())
           if state["action"] in (ADS, BOTH) else Decimal(0))
    if coupons > 180 or ads > 540 or coupons + ads > state["budget"]:
        raise ValueError("累计超出原分项限额")
    orders = sum(r["orders"] for r in rows.values())
    state.update(ledger=rows, orders=orders, coupon_cost=coupons, ads_cost=float(ads),
                 spent=float(coupons + ads), status="已复核", notice_day=str(day),
                 receipt=f"{day} 模拟{state['action']}复核完成，已结算 {len(rows)} 日共 {orders} 单。"
                         f"实验内核销成本 {coupons} 元，推广费 {ads:.2f} 元，共 {coupons + ads:.2f} 元。"
                         "未重新发券或调整预算，不对单项归因。")
