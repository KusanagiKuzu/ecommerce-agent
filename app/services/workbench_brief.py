"""工作台的短期对话历史和按需方案需求整理。"""
from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .workbench_prompts import build_brief_system_prompt


def sanitize_chat_history(raw_history: Any, *, max_turns: int = 6, max_chars: int = 400) -> list[dict[str, str]]:
    if not isinstance(raw_history, list) or max_turns <= 0 or max_chars <= 0:
        return []
    recent = []
    for entry in reversed(raw_history):
        if not isinstance(entry, dict) or entry.get("role") not in ("user", "assistant"):
            continue
        content = entry.get("content", entry.get("text"))
        if isinstance(content, str) and content.strip():
            recent.append({"role": entry["role"], "content": content.strip()[:max_chars].rstrip()})
            if len(recent) == max_turns * 2:
                break
    return recent[::-1]


class PlanBrief(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    intent: Literal["create_plan", "edit_plan", "repair_plan", "clarify_needed", "chat_or_explain"]
    scope_type: Literal["market", "store", "hybrid", "unclear"] = "unclear"
    normalized_keyword: str = ""
    keyword_source: Literal["current_user", "history_user", "current_plan", "none"] = "none"
    store: str = ""
    platforms: list[Literal["all", "tmall", "jd", "douyin"]] = Field(default_factory=lambda: ["all"])
    metric: Literal["月销量", "月销售额", "平均成交价"] = "月销量"
    sub_goals: list[str] = Field(default_factory=list)
    missing_info: list[str] = Field(default_factory=list)
    followup_question: str = ""


def resolve_store_from_message(message: str, available_stores: list[str]) -> str | None:
    exact = max((s for s in available_stores if s and s in message), key=len, default=None)
    if exact:
        return exact
    platforms = set(re.findall(r"(天猫|抖音|京东|淘宝)\s*的?(?:这家|那家|店|旗舰店)", message))
    if len(platforms) != 1:
        return None
    platform = platforms.pop()
    matches = {s for s in available_stores if s and platform in s}
    return matches.pop() if len(matches) == 1 else None


def is_store_focused(plan: dict) -> bool:
    kinds = {block.get("type") for block in plan.get("blocks", [])}
    return bool(kinds & {"trend", "review"}) and not kinds & {"market_trend", "fetch"}


def align_store_target(plan: dict, products: list[dict]) -> dict | None:
    """仅用同店的商品全名校正筛选；候选没有共同品类词时保留原方案。"""
    target = plan.get("target") or {}
    store = target.get("store")
    keyword = str(target.get("keyword") or "").strip()
    if not store or not keyword or not is_store_focused(plan):
        return None
    names = {p["name"] for p in products if p.get("shop_name") == store and p.get("name")}
    if not names or target.get("sku") in names or any(keyword in name for name in names):
        return None

    # 用分隔符保留泛词边界，避免把泛词两侧的字拼成新的品类词。
    specific = re.sub(r"女装|男装|商品|产品|店内|本店|新款|热销|全部|所有", " ", keyword)
    parts = re.findall(r"[\u4e00-\u9fff]{2,}", specific)
    pairs = {part[i:i + 2] for part in parts for i in range(len(part) - 1)}
    matched = {name for name in names if any(pair in name for pair in pairs)}
    if not matched:
        return None
    if len(matched) == 1:
        token = matched.pop()
        target["sku"] = token
        result = {"matched_sku": token, "original_keyword": keyword, "mode": "exact_sku"}
    else:
        token = ""
        for part in parts:
            for start in range(len(part) - 1):
                for end in range(start + max(2, len(token) + 1), len(part) + 1):
                    candidate = part[start:end]
                    if not all(candidate in name for name in matched):
                        break
                    token = candidate
        if not token:
            return None
        result = {"matched_keyword": token, "original_keyword": keyword,
                  "count": len(matched), "mode": "narrowed_keyword"}

    target["keyword"] = token
    for block in plan["blocks"]:
        if block["type"] == "review":
            block.setdefault("params", {})["keyword"] = token
        elif block["type"] == "trend" and result["mode"] == "exact_sku":
            block.setdefault("params", {})["sku"] = token
    return result


def is_whole_store_request(message: str, store: str | None) -> bool:
    return bool(store and re.fullmatch(
        r"(?:请|帮我)?(?:对|分析|查看)?(?:我的)?" + re.escape(store)
        + r"的?(?:所有商品|全部商品|全店商品)(?:进行分析|分析)?[。？]?", message.strip()
    ))


def should_run_brief_stage(message: str, history: list[dict], current_playbook: dict,
                           current_validation: dict, available_stores: list[str]) -> bool:
    text = message.strip()
    store = resolve_store_from_message(text, available_stores)
    if not text or is_whole_store_request(text, store) or text in ("补齐", "修复", "补全", "调整顺序"):
        return False
    # 纯提问、解释当前方案步骤或询问如何点击运行，不走需求标准化，直接交给主助手回答。
    has_edit_verb = bool(re.search(r"新建|创建|修改|调整|增加|新增|添加|插入|加入|删除|移除|改成|改为|换成|去掉|加上|补齐|重排|另做", text))
    is_plan_question = bool(re.search(
        r"干嘛|做什么|干什么|解释|说说.*方案|每一步|怎么运行|点击运行|运行方案吗|然后呢|为什么|啥意思|什么意思|怎么操作|怎么用",
        text,
    ))
    if is_plan_question and not has_edit_verb and current_playbook.get("blocks"):
        return False
    if re.fullmatch(r"(?:请)?(?:帮我)?(?:做|创建|新建|设计)(?:一?[个份套])?(?:选品|商品分析|市场分析)?方案[。]?", text):
        return False
    if re.fullmatch(r"(?:就查|关键词[是为：:]?)\s*[\w-]+", text):
        return False
    if re.search(r"刚才|上面|那个|换成|顺便|一起|摸一下|看看.*再|然后|结合|新品|选品|对比|差评", text):
        return True
    if len(text) >= 16 or re.search(r"[，,；;].+", text):
        return True
    keyword = (current_playbook.get("target") or {}).get("keyword")
    if not history or store or (keyword and keyword in text):
        return False
    missing = any(i.get("code") == "missing_param" for i in current_validation.get("issues", []))
    return not (missing and re.fullmatch(r"[\w-]+", text) and not re.search(r"京东|天猫|抖音|继续|再|换|改", text))


def normalize_plan_brief(llm, *, message, history, current_playbook, current_validation,
                         available_stores, kb_context) -> PlanBrief | None:
    try:
        payload = json.dumps({
            "user_message": message, "chat_history": history, "current_playbook": current_playbook,
            "current_validation": current_validation, "available_stores": available_stores,
            "knowledge_context": kb_context,
        }, ensure_ascii=False)
        raw = llm.generate(build_brief_system_prompt(), payload, structured=True)
        brief = PlanBrief.model_validate_json(re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip()))
        keyword = brief.normalized_keyword.casefold()
        old = (current_playbook.get("target") or {}).get("keyword") or ""
        if keyword and keyword in message.casefold():
            brief.keyword_source = "current_user"
        elif keyword and any(h["role"] == "user" and keyword in h["content"].casefold() for h in history):
            brief.keyword_source = "history_user"
        elif keyword and keyword == old.casefold():
            brief.keyword_source = "current_plan"
        else:
            brief.normalized_keyword = ""
            brief.keyword_source = "none"
        if brief.store not in available_stores:
            brief.store = ""
        return brief
    except Exception:
        return None
