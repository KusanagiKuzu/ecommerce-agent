"""工作台 Agentic RAG 闭环：由主模型按需发起检索、审片质检并在偏题时打回重搜（最多 2 轮）。"""
from __future__ import annotations

import json
import logging
from typing import Any

from app.agents.llm import answer_text

from .workbench_kb import search_workbench_knowledge_direct

logger = logging.getLogger(__name__)

SEARCH_KNOWLEDGE_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "search_knowledge",
        "description": (
            "按需检索 AURA 工作台内置使用说明（system）、电商经营诊断方法论（domain）或用户上传资料（user）。"
            "仅在确实需要核对系统功能、数据口径、模块规则、经营方法或用户文档时调用；"
            "若只需分析当前店铺已有数据或普通聊天，不要调用。"
            "拿到切片后请自行审查是否真正切题：无关就直接忽略，搜偏了可换更精准的关键词重新调用一次。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "提炼后的精准中文检索词（2 至 40 字），去掉情绪词和无意义语气词。",
                },
                "scope": {
                    "type": "string",
                    "enum": ["system", "domain", "user", "all"],
                    "description": "检索范围：system 查工作台功能与口径，domain 查电商分析方法，user 查用户上传资料，all 跨全部范围。",
                },
            },
            "required": ["query"],
        },
    },
}


def _format_tool_hits(hits: list[dict[str, Any]], remaining_rounds: int) -> str:
    if not hits:
        hint = "可换更精准的关键词重搜一次，或直接按已有上下文诚实说明。" if remaining_rounds > 0 else "已达检索上限，请直接基于已有上下文诚实回答，不要编造。"
        return f"未检索到高相关知识切片。{hint}"
    labels = {"system": "使用说明", "domain": "经营方法", "user": "用户资料"}
    lines = []
    for idx, hit in enumerate(hits, 1):
        label = labels.get(hit.get("namespace", "user"), "资料")
        source = str(hit.get("source") or hit.get("name") or "")
        score = round(float(hit.get("score") or 0.0), 3)
        content = str(hit.get("content") or hit.get("text") or "").strip()
        lines.append(f"[{idx}] {label} · {source}（相关度 {score}）\n{content}")
    critique = (
        "请先审查以上切片是否真正切题且与当前对话无矛盾：相关再采纳，不相关直接丢弃；"
        + ("若明显偏题且确实缺资料，可换精准检索词再调用一次 search_knowledge。" if remaining_rounds > 0 else "已达检索上限，请直接输出最终严格 JSON。")
    )
    return "\n\n".join(lines) + "\n\n" + critique


def _parse_tool_args(raw_args: Any) -> tuple[str, str]:
    if isinstance(raw_args, dict):
        parsed = raw_args
    else:
        try:
            parsed = json.loads(str(raw_args or "{}"))
        except ValueError:
            parsed = {}
    if not isinstance(parsed, dict):
        parsed = {}
    query = str(parsed.get("query") or "").strip()[:60]
    scope = str(parsed.get("scope") or "all").strip().lower()
    if scope not in ("system", "domain", "user", "all"):
        scope = "all"
    return query, scope


def run_agentic_compose(
    llm: Any,
    *,
    system_prompt: str,
    user_payload: dict[str, Any],
    rag_engine: Any = None,
    db: Any = None,
    owner_id: str = "",
    max_search_rounds: int = 2,
) -> tuple[str, list[dict[str, Any]]]:
    """执行有上限的 Agentic RAG Loop；无工具能力或无知识引擎时平滑回退单次 structured generate。"""
    payload_text = json.dumps(user_payload, ensure_ascii=False)
    complete_fn = getattr(llm, "complete", None)
    if rag_engine is None or db is None or not callable(complete_fn):
        return llm.generate(system_prompt, payload_text, structured=True), []

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": payload_text},
    ]
    collected_hits: list[dict[str, Any]] = []
    search_rounds = 0

    while search_rounds < max_search_rounds:
        msg = complete_fn(
            messages,
            structured=False,
            tools=[SEARCH_KNOWLEDGE_TOOL],
            tool_choice="auto",
        )
        tool_calls = msg.get("tool_calls") if isinstance(msg, dict) else None
        if not tool_calls:
            text = answer_text(msg).strip()
            # 启用 tools 时部分模型会直接返回纯中文而非 JSON；补做一次 structured=True 格式化，绝不误跌入 fallback。
            if text.startswith("{") and text.endswith("}"):
                return text, collected_hits
            try:
                json.loads(text)
                return text, collected_hits
            except ValueError:
                pass
            if text:
                messages.append({"role": "assistant", "content": text})
                messages.append({"role": "user", "content": "请严格按系统提示要求的 JSON 格式输出你刚才的完整回复，不要省略任何模块或说明。"})
            final_msg = complete_fn(messages, structured=True)
            return answer_text(final_msg), collected_hits

        messages.append(
            {
                "role": "assistant",
                "content": msg.get("content") or "",
                "tool_calls": tool_calls,
            }
        )
        search_rounds += 1
        remaining = max(0, max_search_rounds - search_rounds)

        for call in tool_calls:
            call_id = str(call.get("id") or f"kb_{search_rounds}")
            fn = call.get("function") if isinstance(call, dict) else None
            fn_name = fn.get("name") if isinstance(fn, dict) else ""
            if fn_name != "search_knowledge":
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": "不支持该工具，请直接输出最终严格 JSON。",
                    }
                )
                continue
            query, scope = _parse_tool_args(fn.get("arguments") if isinstance(fn, dict) else "{}")
            hits: list[dict[str, Any]] = []
            if query:
                try:
                    hits = search_workbench_knowledge_direct(
                        rag_engine, db, query=query, scope=scope, owner_id=owner_id, top_k=3
                    )
                except Exception as exc:
                    logger.warning("Agentic RAG tool search failed: %s", type(exc).__name__)
            collected_hits.extend(hits)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": _format_tool_hits(hits, remaining),
                }
            )

    final_msg = complete_fn(messages, structured=True)
    return answer_text(final_msg), collected_hits
