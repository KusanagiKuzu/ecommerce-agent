from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any


def ratio(numerator, denominator):
    if numerator is None or not denominator:
        return None
    return round(Decimal(numerator) / Decimal(denominator), 6)


def growth(current, previous):
    if current is None or not previous:
        return None
    return ratio(current - previous, previous)


def known_sum(rows, field: str):
    values = [getattr(row, field) for row in rows if getattr(row, field) is not None]
    return sum(values) if values else None


def _aggregate_rate(rows, numerator: str, denominator: str):
    matched = [
        row
        for row in rows
        if getattr(row, numerator) is not None and getattr(row, denominator) is not None
    ]
    return ratio(known_sum(matched, numerator), known_sum(matched, denominator))


def _window_avg_units(series, end_day: date, days: int) -> float | None:
    start_day = end_day - timedelta(days=days - 1)
    samples = [
        row.units
        for row in series
        if start_day <= row.day <= end_day and row.units is not None
    ]
    if not samples:
        return None
    return round(float(Decimal(sum(samples)) / len(samples)), 2)


def calculate_daily_metrics(day: date, rows: list[Any]):
    groups = defaultdict(list)
    for row in rows:
        groups[row.store, row.sku].append(row)

    result: list[dict[str, Any]] = []
    today = []
    baseline_start = day - timedelta(days=7)

    for (store, sku), series in sorted(groups.items()):
        series.sort(key=lambda r: r.day)
        current = next((row for row in series if row.day == day), None)
        if current is None:
            continue
        today.append(current)

        history_7d = [row for row in series if baseline_start <= row.day < day]
        window_8d = [row for row in series if baseline_start <= row.day <= day]
        samples_8d = [row.units for row in window_8d if row.units is not None]
        average_dec = (
            Decimal(sum(samples_8d)) / len(samples_8d) if samples_8d else None
        )
        prior = next((row for row in series if row.day == day - timedelta(days=1)), None)

        by_day = {row.day: row for row in series}
        recent_3d = [
            by_day[day - timedelta(days=offset)].units
            for offset in (2, 1, 0)
            if (day - timedelta(days=offset)) in by_day
            and by_day[day - timedelta(days=offset)].units is not None
        ]
        three_day_decline = (
            len(recent_3d) == 3 and recent_3d[0] > recent_3d[1] > recent_3d[2]
        )
        sales_trend_7d = [
            int(by_day[day - timedelta(days=offset)].units or 0)
            if (day - timedelta(days=offset)) in by_day
            and by_day[day - timedelta(days=offset)].units is not None
            else 0
            for offset in reversed(range(7))
        ]

        result.append(
            {
                "store": store,
                "sku": sku,
                "date": day.isoformat(),
                "units": current.units,
                "sales": current.sales,
                "units_change": growth(current.units, prior.units) if prior else None,
                "sales_change": growth(current.sales, prior.sales) if prior else None,
                "avg_units_7d": _window_avg_units(series, day, 7),
                "avg_units_14d": _window_avg_units(series, day, 14),
                "avg_units_30d": _window_avg_units(series, day, 30),
                "sales_trend_7d": sales_trend_7d,
                "three_day_sales_decline": three_day_decline,
                "visitors": current.visitors,
                "orders": current.orders,
                "refunds": current.refunds,
                "conversion": ratio(current.orders, current.visitors),
                "refund_rate": ratio(current.refunds, current.orders),
                "baseline_conversion": _aggregate_rate(history_7d, "orders", "visitors"),
                "baseline_refund_rate": _aggregate_rate(history_7d, "refunds", "orders"),
                "stock": current.stock,
                "stock_days": ratio(current.stock, average_dec),
                "sales_samples": len(samples_8d),
                "recent_reviews": [
                    {"day": row.day.isoformat(), "text": row.review}
                    for row in [*history_7d, current][-7:]
                    if row.review
                ],
            }
        )

    def comparable_growth(field: str):
        now = {(row.store, row.sku): getattr(row, field) for row in today}
        pairs = [
            (now[row.store, row.sku], getattr(row, field))
            for row in rows
            if row.day == day - timedelta(days=1)
            and now.get((row.store, row.sku)) is not None
            and getattr(row, field) is not None
        ]
        return growth(
            sum(current_val for current_val, _ in pairs),
            sum(prior_val for _, prior_val in pairs),
        )

    summary: dict[str, Any] = {
        field: known_sum(today, field)
        for field in ("units", "sales", "visitors", "orders", "refunds")
    }
    summary.update(
        sku_count=len(today),
        conversion=_aggregate_rate(today, "orders", "visitors"),
        refund_rate=_aggregate_rate(today, "refunds", "orders"),
        units_change=comparable_growth("units"),
        sales_change=comparable_growth("sales"),
    )
    return summary, result
