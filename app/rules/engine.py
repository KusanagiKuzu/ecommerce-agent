from __future__ import annotations

from decimal import Decimal
from math import ceil, sqrt
from typing import Any


def detect_alerts(metrics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """统一规则引擎：融合转化率下滑、退款率上升、库存预警与原版销量骤降/连续3日下滑告警及上下文。"""
    alerts: list[dict[str, Any]] = []
    for item in metrics:
        store = item["store"]
        sku = item["sku"]
        date_val = item.get("date")
        reviews = item.get("recent_reviews", [])

        # 订单和件数分开。两组三日合计的差至少超过约两倍历史波动。
        comparison = item.get("order_comparison")
        if comparison and comparison["previous"] >= 30:
            previous, current = comparison["previous"], comparison["current"]
            threshold = max(10, ceil(previous / 4), ceil(2 * sqrt(6) * comparison["daily_std"]))
            if previous - current >= threshold:
                alerts.append(_build_alert(
                    date_val=date_val, store=store, sku=sku, code="orders_drop",
                    label="订单下降", severity="high" if current * 3 <= previous * 2 else "medium",
                    reason=f"最近三天订单从前期 {previous} 单降至 {current} 单，减少 {previous - current} 单",
                    value=current, reference=previous, stock=item.get("stock"), reviews=reviews,
                    unit="orders", extra_context={**comparison, "threshold": previous - threshold},
                ))

        # 1. 转化率下滑（较前7日均值下降 >= 20%）
        conv, base_conv = item.get("conversion"), item.get("baseline_conversion")
        if conv is not None and bool(base_conv) and conv <= base_conv * Decimal("0.8"):
            severity = "high" if conv <= base_conv * Decimal("0.6") else "medium"
            alerts.append(
                _build_alert(
                    date_val=date_val,
                    store=store,
                    sku=sku,
                    code="conversion",
                    label="转化率下滑",
                    severity=severity,
                    reason="当日成交转化率较近7日基准下降超过 20%",
                    value=conv,
                    reference=base_conv,
                    stock=item.get("stock"),
                    reviews=reviews,
                    unit="ratio",
                )
            )

        # 2. 退款率上升（较前7日基准上升 >= 3 个百分点）
        ref_rate, base_ref = item.get("refund_rate"), item.get("baseline_refund_rate")
        if (
            ref_rate is not None
            and base_ref is not None
            and ref_rate - base_ref >= Decimal("0.03")
        ):
            severity = "high" if ref_rate >= Decimal("0.10") else "medium"
            alerts.append(
                _build_alert(
                    date_val=date_val,
                    store=store,
                    sku=sku,
                    code="refund_rate",
                    label="退款率上升",
                    severity=severity,
                    reason="当日退款率较近7日基准上升超过 3 个百分点",
                    value=ref_rate,
                    reference=base_ref,
                    stock=item.get("stock"),
                    reviews=reviews,
                    unit="ratio",
                )
            )

        # 3. 库存不足（库存为 0 或可售天数 < 7 天）
        stock = item.get("stock")
        stock_days = item.get("stock_days")
        if stock == 0 or (
            item.get("sales_samples", 0) >= 3
            and stock_days is not None
            and stock_days < 7
        ):
            severity = (
                "high"
                if stock == 0 or (stock_days is not None and stock_days < 3)
                else "medium"
            )
            reason = (
                "当前可售库存已归零，存在断货风险"
                if stock == 0
                else f"当前预计可售天数低于 7 天安全阈值（当前 {round(float(stock_days), 1)} 天）"
            )
            alerts.append(
                _build_alert(
                    date_val=date_val,
                    store=store,
                    sku=sku,
                    code="stock",
                    label="库存不足",
                    severity=severity,
                    reason=reason,
                    value=stock_days,
                    reference=7,
                    stock=stock,
                    reviews=reviews,
                    unit="days",
                )
            )

        # 4. 原版 electric 销量骤降告警（近7日有稳定样本且当日销量低于近7日均值 50%）
        units = item.get("units")
        avg_7d = item.get("avg_units_7d")
        if (
            item.get("sales_samples", 0) >= 4
            and units is not None
            and avg_7d
            and avg_7d >= 4
            and units < round(avg_7d * 0.5, 2)
        ):
            decline_ratio = round((avg_7d - float(units)) / avg_7d, 4)
            alerts.append(
                _build_alert(
                    date_val=date_val,
                    store=store,
                    sku=sku,
                    code="sales_drop",
                    label="销量骤降",
                    severity="high",
                    reason="当日销量低于近 7 日平均销量 50%",
                    value=units,
                    reference=avg_7d,
                    stock=stock,
                    reviews=reviews,
                    unit="units",
                    extra_context={"decline_ratio": decline_ratio},
                )
            )
        elif (
            item.get("sales_samples", 0) >= 3
            and avg_7d
            and item.get("three_day_sales_decline")
        ):
            # 5. 原版 electric 连续 3 日销量下降
            recent_3d = (item.get("sales_trend_7d") or [])[-3:]
            alerts.append(
                _build_alert(
                    date_val=date_val,
                    store=store,
                    sku=sku,
                    code="sales_declining_3d",
                    label="连续销量下滑",
                    severity="medium",
                    reason="连续 3 日销量持续下降",
                    value=units,
                    reference=avg_7d,
                    stock=stock,
                    reviews=reviews,
                    unit="units",
                    extra_context={"trend_3d": recent_3d},
                )
            )

    return alerts


def evaluate_alert_rules(metrics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return detect_alerts(metrics)


def _build_alert(
    *,
    date_val: Any,
    store: str,
    sku: str,
    code: str,
    label: str,
    severity: str,
    reason: str,
    value: Any,
    reference: Any,
    stock: Any,
    reviews: list[dict],
    unit: str,
    extra_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rule_context: dict[str, Any] = {
        "observed": float(value) if isinstance(value, Decimal) else value,
        "baseline": float(reference) if isinstance(reference, Decimal) else reference,
        "threshold": float(reference) if isinstance(reference, Decimal) else reference,
        "unit": unit,
    }
    if extra_context:
        rule_context.update(extra_context)
    return {
        "date": date_val,
        "code": code,
        "alert_type": code,
        "label": label,
        "severity": severity,
        "reason": reason,
        "store": store,
        "sku": sku,
        "value": value,
        "reference": reference,
        "stock": stock,
        "reviews": reviews,
        "rule_context": rule_context,
    }
