from __future__ import annotations

from typing import Any

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def build_director_report(run_date: str, alerts: list[dict[str, Any]]) -> dict[str, Any]:
    """构建总监级日报风险分布与重点异常摘要（原版 electric 逻辑适配多店铺场景）。"""
    severity_counts = {"high": 0, "medium": 0, "low": 0}
    module_counts = {
        "sales": 0,
        "traffic": 0,
        "inventory": 0,
        "quality": 0,
        "other": 0,
    }
    for alert in alerts:
        severity = alert.get("severity", "medium")
        severity_counts[severity] = severity_counts.get(severity, 0) + 1
        module = _module_for_alert(alert.get("alert_type") or alert.get("code", ""))
        module_counts[module] = module_counts.get(module, 0) + 1

    sorted_alerts = sorted(
        alerts,
        key=lambda alert: (
            SEVERITY_ORDER.get(alert.get("severity", "medium"), 1),
            alert.get("store", ""),
            alert.get("sku", ""),
        ),
    )
    top_risks = [
        {
            "id": alert.get("id"),
            "store": alert.get("store", ""),
            "sku": alert.get("sku", ""),
            "alert_type": alert.get("alert_type") or alert.get("code", ""),
            "label": alert.get("label", ""),
            "severity": alert.get("severity", "medium"),
            "status": alert.get("status", "pending"),
            "summary": _short_text(
                (alert.get("agent_result") or {}).get("summary")
                or alert.get("reason")
                or alert.get("label", ""),
                limit=90,
            ),
            "recommended_actions": _list(
                (alert.get("agent_result") or {}).get("recommended_actions", []),
                limit=2,
            ),
        }
        for alert in sorted_alerts[:10]
    ]
    pending_count = sum(
        1 for alert in alerts if alert.get("status", "pending") == "pending"
    )
    summary = (
        f"{run_date} 经营简报：共发现 {len(alerts)} 个异常，"
        f"高风险 {severity_counts.get('high', 0)} 个，中风险 {severity_counts.get('medium', 0)} 个，"
        f"待处理 {pending_count} 个。"
    )
    return {
        "date": run_date,
        "summary": summary,
        "risk_count": len(alerts),
        "pending_count": pending_count,
        "severity_counts": severity_counts,
        "module_counts": module_counts,
        "top_risks": top_risks,
    }


def _module_for_alert(alert_type: str) -> str:
    if alert_type in {"orders_drop", "sales", "sales_drop", "sales_declining_3d"}:
        return "sales"
    if alert_type in {"conversion", "traffic_drop"}:
        return "traffic"
    if alert_type in {"stock", "inventory_below_safety", "inventory_below_replenishment"}:
        return "inventory"
    if alert_type in {"refund_rate", "quality_risk"}:
        return "quality"
    return "other"


def _short_text(value: Any, *, limit: int) -> str:
    text = str(value or "").replace("\n", " ").strip()
    return text[:limit]


def _list(value: Any, *, limit: int) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item)[:90] for item in value[:limit]]
