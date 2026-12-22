"""同一对象的广告归因日报。口径独立于经营推广费占比。"""
from datetime import UTC, date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from app.db.models import AdFact


# 只用于提示是否需要更多样本。保留版本，历史汇报沿用当时的判断。
MIN_ORDERS = 10
MIN_CLICKS = 100
SAMPLE_RULE = (f"AURA 样本提示规则 v1：任一期归因订单不足 {MIN_ORDERS} 单或点击不足 "
               f"{MIN_CLICKS} 次时提示样本偏少。该规则不决定预算，也不代表统计显著性。")
BUDGET_LIMIT = ("当前证据不含平台预算修改记录，无法确认是否调过预算。"
                "请核对同一账户、活动的修改时间、修改前后金额和平台回执。")


def sample_warning(conversions):
    return any(int(m["numerator"]) < MIN_ORDERS or int(m["denominator"]) < MIN_CLICKS
               for m in conversions)


def cost_comparison(metrics):
    """用原始广告花费与归因订单计算，兼容未保存 CPA 字段的旧计划。"""
    costs = []
    for period in metrics:
        spend = Decimal(period["acos"]["numerator"])
        orders = int(period["conversion"]["numerator"])
        costs.append(spend / orders if orders else None)
    before, after = costs
    change = (after / before - 1) * 100 if before and after is not None else None
    return {
        "values": [str(c.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if c is not None else None
                   for c in costs],
        "change_pct": str(change.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if change is not None else None,
    }


def summarize_period(rows: list[AdFact], start: date, end: date) -> dict:
    by_day = {row.day: row for row in rows if start <= row.day <= end}
    missing, pending, sources = [], [], []
    spend = sales = Decimal("0.00")
    clicks = orders = 0
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        row = by_day.get(day)
        if row is None:
            missing.append(day.isoformat())
            continue
        cutoff = row.as_of.replace(tzinfo=UTC).astimezone(ZoneInfo(row.timezone))
        if (cutoff.date() - day).days < row.window_days:
            pending.append(day.isoformat())
        spend += row.spend
        sales += row.attributed_sales
        clicks += row.clicks
        orders += row.orders
        sources.append({
            "day": day.isoformat(), "as_of": row.as_of.isoformat() + "Z",
            "revision": row.revision, "line": row.line, "batch_id": row.batch_id,
        })

    def metric(numerator, denominator, unit, label):
        reason = None
        value = None
        if missing:
            reason = "缺少日报，无法计算完整区间"
        elif not denominator:
            reason = f"{label}为零"
        else:
            value = str((Decimal(numerator) / denominator).quantize(Decimal(unit), rounding=ROUND_HALF_UP))
        return {"value": value, "reason": reason,
                "numerator": str(numerator), "denominator": str(denominator)}

    return {
        "start": start.isoformat(), "end": end.isoformat(),
        "missing_days": missing, "pending_days": pending, "sources": sources,
        "metrics": {
            "acos": metric(spend, sales, "0.000001", "广告归因销售额"),
            "cpc": metric(spend, clicks, "0.01", "点击数"),
            "conversion": metric(orders, clicks, "0.000001", "点击数"),
            "aov": metric(sales, orders, "0.01", "归因订单数"),
        },
    }
