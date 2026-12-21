"""对话执行记录只包含调用标识、名称、状态、耗时和计量信息。"""
from math import isfinite


def clean_event(event: dict) -> dict | None:
    if not isinstance(event, dict):
        return None
    kind = event.get("type")
    if kind in ("tool_start", "tool_end"):
        tool = event.get("tool")
        return {"type": kind, "tool": tool[:160]} if isinstance(tool, str) and tool else None
    if kind not in ("model_start", "model_end"):
        return None
    data = {"type": kind}
    for key in ("call_id", "model", "stage"):
        value = event.get(key)
        if not isinstance(value, str):
            return None
        data[key] = value[:160]
    if kind == "model_end":
        if event.get("status") not in ("success", "error", "cancelled"):
            return None
        data["status"] = event["status"]
        elapsed = event.get("elapsed_ms")
        if type(elapsed) in (int, float) and 0 <= elapsed < 2**53 and isfinite(elapsed):
            data["elapsed_ms"] = elapsed
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = event.get(key)
            if type(value) is int and 0 <= value < 2**53:
                data[key] = value
    return data


def clean_trace(events) -> list[dict]:
    if not isinstance(events, list):
        return []
    return [item for event in events if (item := clean_event(event)) is not None]
