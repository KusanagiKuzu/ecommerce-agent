"""同一对象的广告归因日报。口径独立于经营推广费占比。"""
from datetime import UTC, date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from app.db.models import AdFact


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
