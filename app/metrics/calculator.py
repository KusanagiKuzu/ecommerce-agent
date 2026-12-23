from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from statistics import pstdev

MONEY_QUANT = Decimal("0.01")

FINANCE_FIELDS: tuple[str, ...] = (
    "sales",
    "product_cost",
    "ad_spend",
    "platform_fee",
    "logistics_fee",
    "refund_amount",
)

FINANCE_FIELD_LABELS: dict[str, str] = {
    "sales": "销售额(sales)",
    "product_cost": "商品成本(product_cost)",
    "ad_spend": "推广/广告费(ad_spend)",
    "platform_fee": "平台佣金/服务费(platform_fee)",
    "logistics_fee": "物流/运费(logistics_fee)",
    "refund_amount": "退款金额(refund_amount)",
}

FINANCE_FORMULAS: dict[str, str] = {
    "gross_profit": "sales - refund_amount - product_cost",
    "gross_margin": "gross_profit / sales",
    "net_profit": "sales - refund_amount - product_cost - ad_spend - platform_fee - logistics_fee",
    "net_margin": "net_profit / sales",
    "ad_roi": "sales / ad_spend",
    "breakeven_roi": "1 / gross_margin",
    "acos": "ad_spend / sales",
    "spend_share": "ad_spend / sales",
    "refund_rate": "refund_amount / sales",
}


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


def order_comparison(day, by_day):
    """按自然日比相邻三天。波动样本只用本期以前的数据。"""
    def values(offsets):
        return [by_day[d].orders for offset in offsets
                if (d := day - timedelta(days=offset)) in by_day and by_day[d].orders is not None]

    current, previous = values(range(3)), values(range(3, 6))
    history = values(range(3, 17))
    if len(current) != 3 or len(previous) != 3 or len(history) < 10:
        return None
    return dict(current=sum(current), previous=sum(previous),
                start=(day - timedelta(days=2)).isoformat(), end=day.isoformat(),
                previous_start=(day - timedelta(days=5)).isoformat(),
                previous_end=(day - timedelta(days=3)).isoformat(),
                history_days=len(history), daily_std=round(pstdev(history), 4))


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
                "order_comparison": order_comparison(day, by_day),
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


def _to_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _quantize_money(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    return value.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def _strict_decimal_sum(rows: list[Any], field: str) -> Decimal | None:
    """严格汇总财务字段：只要任一行缺失（None）即返回 None，严禁将 None 当作 0。"""
    if not rows:
        return None
    total = Decimal("0")
    for row in rows:
        val = _to_decimal(getattr(row, field, None))
        if val is None:
            return None
        total += val
    return _quantize_money(total)


def calculate_finance_metrics(rows: list[Any]) -> dict[str, Any]:
    """基于 StoreDaily 记录进行确定性 Decimal 财务核算，严格遵循反幻觉原则。"""
    row_count = len(rows)
    if row_count == 0:
        return {
            "row_count": 0,
            "sales": None,
            "product_cost": None,
            "ad_spend": None,
            "platform_fee": None,
            "logistics_fee": None,
            "refund_amount": None,
            "gross_profit": None,
            "gross_margin": None,
            "net_profit": None,
            "net_margin": None,
            "ad_roi": None,
            "breakeven_roi": None,
            "loss_making_ad_warning": False,
            "ad_roi_status": "insufficient_data",
            "acos": None,
            "spend_share": None,
            "refund_rate": None,
            "missing_fields": [],
            "missing_row_counts": {},
            "is_complete": False,
            "missing_notice": "当前筛选范围内没有已导入的经营/财务数据，无法核算财务指标。请先导入经营及成本费用明细。",
            "formulas": dict(FINANCE_FORMULAS),
        }

    missing_fields: list[str] = []
    missing_row_counts: dict[str, int] = {}
    totals: dict[str, Decimal | None] = {}

    for field in FINANCE_FIELDS:
        missing_count = sum(1 for row in rows if getattr(row, field, None) is None)
        if missing_count > 0:
            missing_fields.append(field)
            missing_row_counts[field] = missing_count
            totals[field] = None
        else:
            totals[field] = _strict_decimal_sum(rows, field)

    sales = totals["sales"]
    product_cost = totals["product_cost"]
    ad_spend = totals["ad_spend"]
    platform_fee = totals["platform_fee"]
    logistics_fee = totals["logistics_fee"]
    refund_amount = totals["refund_amount"]

    if sales is not None and refund_amount is not None and product_cost is not None:
        gross_profit = _quantize_money(sales - refund_amount - product_cost)
    else:
        gross_profit = None

    gross_margin = ratio(gross_profit, sales)

    if (
        sales is not None
        and refund_amount is not None
        and product_cost is not None
        and ad_spend is not None
        and platform_fee is not None
        and logistics_fee is not None
    ):
        net_profit = _quantize_money(
            sales - refund_amount - product_cost - ad_spend - platform_fee - logistics_fee
        )
    else:
        net_profit = None

    net_margin = ratio(net_profit, sales)
    ad_roi = ratio(sales, ad_spend)
    if gross_margin is not None and gross_margin > Decimal("0"):
        breakeven_roi = (Decimal("1") / gross_margin).quantize(
            Decimal("0.000001"), rounding=ROUND_HALF_UP
        )
    else:
        breakeven_roi = None

    if ad_roi is not None and breakeven_roi is not None:
        loss_making_ad_warning = ad_roi < breakeven_roi
        ad_roi_status = "loss_making" if loss_making_ad_warning else "healthy"
    else:
        loss_making_ad_warning = False
        ad_roi_status = "insufficient_data"

    spend_share = ratio(ad_spend, sales)
    refund_rate = ratio(refund_amount, sales)

    is_complete = len(missing_fields) == 0
    if missing_fields:
        missing_detail = "、".join(
            f"{FINANCE_FIELD_LABELS[field]}缺失 {missing_row_counts[field]}/{row_count} 条"
            for field in missing_fields
        )
        missing_notice: str | None = (
            f"检测到财务字段缺失（{missing_detail}），依赖缺失字段的指标暂无法核算，页面已留空展示（严禁按 0 估算），"
            "请补齐导入对应成本/费用明细后再核算。"
        )
    else:
        missing_notice = None

    return {
        "row_count": row_count,
        "sales": sales,
        "product_cost": product_cost,
        "ad_spend": ad_spend,
        "platform_fee": platform_fee,
        "logistics_fee": logistics_fee,
        "refund_amount": refund_amount,
        "gross_profit": gross_profit,
        "gross_margin": gross_margin,
        "net_profit": net_profit,
        "net_margin": net_margin,
        "ad_roi": ad_roi,
        "breakeven_roi": breakeven_roi,
        "loss_making_ad_warning": loss_making_ad_warning,
        "ad_roi_status": ad_roi_status,
        "acos": spend_share,  # Legacy field for clients reading total sales.
        "spend_share": spend_share,
        "refund_rate": refund_rate,
        "missing_fields": missing_fields,
        "missing_row_counts": missing_row_counts,
        "is_complete": is_complete,
        "missing_notice": missing_notice,
        "formulas": dict(FINANCE_FORMULAS),
    }
