"""Read-only comparison of two equal windows of local store totals."""
from datetime import date, timedelta
from decimal import Decimal

from app.metrics.calculator import growth, ratio


def compare_ad_periods(rows, start: date | None, days: int) -> dict:
    """Never extend the authorized query range or impute absent calendar days."""
    result = {
        "basis": "推广费 / 总销售额，订单为总订单。缺少广告归因数据，不能计算广告 ACOS 或推断因果。",
        "attributed_acos": None,
        "status": "insufficient_data",
    }
    if days < 2 or days % 2:
        return {**result, "reason": "请指定覆盖两期的偶数总天数。"}
    if not rows or start is None:
        return {**result, "reason": "查询范围内没有经营数据。"}
    scopes = {(r.store, r.sku, r.platform) for r in rows}
    if len(scopes) != 1:
        return {**result, "reason": "请限定同一店铺、SKU 和平台后再比较。"}
    store, sku, platform = scopes.pop()
    result["scope"] = {"store": store, "sku": sku, "platform": platform}
    if not platform or not platform.strip():
        return {**result, "reason": "缺少平台信息，无法核实两期口径。"}
    by_day = {r.day: r for r in rows}
    dates = [start + timedelta(days=i) for i in range(days)]
    missing = [d.isoformat() for d in dates if d not in by_day]
    if missing or len(by_day) != len(rows):
        return {**result, "reason": "日期缺失或重复，无法比较。", "missing_days": missing}
    fields = ("orders", "sales", "ad_spend")
    invalid = [k for k in fields if any(getattr(r, k) is None or getattr(r, k) < 0 for r in rows)]
    if invalid:
        return {**result, "reason": "必要字段缺失或为负数。", "invalid_fields": invalid}

    def window(period):
        orders = sum(by_day[d].orders for d in period)
        sales = sum(by_day[d].sales for d in period)
        spend = sum(by_day[d].ad_spend for d in period)
        return {
            "start": period[0].isoformat(), "end": period[-1].isoformat(),
            "sales": sales, "ad_spend": spend, "orders": orders,
            "daily_orders": ratio(orders, len(period)),
            "spend_share": ratio(spend, sales),
        }

    half = days // 2
    before, after = window(dates[:half]), window(dates[half:])
    result.update(baseline=before, current=after)
    if not before["sales"] or not after["sales"]:
        return {**result, "reason": "有一期总销售额为零，推广费占比不可比。"}
    delta = (after["ad_spend"] / after["sales"] - before["ad_spend"] / before["sales"]) * 100
    return {
        **result, "status": "compared",
        "spend_share_change_pp": delta.quantize(Decimal("0.0001")),
        "orders_growth": growth(after["orders"], before["orders"]),
        "lower_share_fewer_orders": delta < 0 and after["orders"] < before["orders"],
        "notice": "基期订单为零，订单变化率无定义。" if not before["orders"] else "仅作描述性对比，请核实样本量及同期其他变化。",
    }
