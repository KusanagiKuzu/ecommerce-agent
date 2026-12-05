from __future__ import annotations

import json
import re
from typing import Any


def load_agent_payload(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fenced:
        text = fenced.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if 0 <= start < end:
            text = text[start : end + 1]
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def parse_agent_response(
    raw: Any,
    *,
    severity: str,
    summary_limit: int = 160,
    item_limit: int = 160,
) -> dict[str, Any]:
    payload = load_agent_payload(raw)
    if not isinstance(payload, dict):
        return _missing_analysis(severity)

    root_causes = _list(
        payload.get("root_causes") or payload.get("possible_causes"),
        limit=3,
        max_chars=item_limit,
    )
    diagnostic_checks = _list(
        payload.get("diagnostic_checks"), limit=4, max_chars=item_limit
    )
    recommended_actions = _list(
        payload.get("recommended_actions"), limit=4, max_chars=item_limit
    )
    summary = _short_text(payload.get("summary"), limit=summary_limit)
    if not summary:
        return _missing_analysis(severity)

    return {
        "summary": summary,
        "root_causes": root_causes,
        "possible_causes": root_causes,
        "diagnostic_checks": diagnostic_checks,
        "recommended_actions": recommended_actions,
        "priority": _priority(payload.get("priority"), severity),
        "immediate_action_required": _bool(
            payload.get("immediate_action_required"),
            default=severity == "high",
        ),
    }


def _missing_analysis(severity: str) -> dict[str, Any]:
    return {
        "summary": "Agent 未返回可解析的真实分析结果。",
        "root_causes": [],
        "possible_causes": [],
        "diagnostic_checks": [],
        "recommended_actions": [],
        "priority": _priority(None, severity),
        "immediate_action_required": severity == "high",
    }


def _list(value: Any, *, limit: int, max_chars: int = 160) -> list[str]:
    if not isinstance(value, list):
        return []
    return [
        text
        for item in value[:limit]
        if (text := _short_text(item, limit=max_chars))
    ]


def _short_text(value: Any, *, limit: int) -> str:
    if value is None:
        return ""
    text = str(value).strip().replace("\n", " ")
    text = re.sub(r"^#+\s*", "", text)
    text = re.sub(r"\s+", " ", text)
    return text[:limit]


def _priority(value: Any, severity: str) -> int:
    default = {"high": 1, "medium": 2, "low": 3}.get(severity, 2)
    try:
        priority = int(value)
    except (TypeError, ValueError):
        return default
    return priority if priority in {1, 2, 3} else default


def _bool(value: Any, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.lower() in {"true", "1", "yes", "是"}
    return default
