"""把工作台回复整理成运营人员可以直接阅读的中文。"""
from __future__ import annotations

import re

_LABELS = {
    "readonly_context": "已有数据", "current_validation": "方案检查结果",
    "market_trend": "跨市场热度与搜索量", "product_list": "热销商品列表分析",
    "market_insight": "市场解析与评价", "product_design": "新品设计与开发方案",
    "watch_monitor": "单品监控与变动报告", "params": "设置", "target": "分析目标",
    "keyword": "关键词", "platform": "平台", "metric": "指标", "store": "店铺",
    "products": "商品数据", "issues": "待补充内容", "blocks": "模块",
    "mcp": "数据查询", "allow_network": "联网权限", "prompt_template": "模块说明",
}
_TOKEN = re.compile(r"(?<![a-z0-9_])(" + "|".join(_LABELS) + r"|mcp[_:.][\w.:-]+|[a-z]+(?:_[a-z]+)+)(?![a-z0-9_])", re.I | re.ASCII)
_HEADER = re.compile(r"(?m)^(?:\s*[\[【][^\n\]】]*·[^\n\]】]*[\]】]\s*)+")
_MODE = re.compile(r'\{\s*"mode"\s*:')
_FENCE = re.compile(r"```.*?(?:```|$)", re.S)


def contains_jargon_or_raw_table(text: str) -> bool:
    return bool(_TOKEN.search(text) or _MODE.search(text) or any(line.count("|") >= 2 for line in text.splitlines()))


def summarize_playbook_plain(playbook: dict) -> str:
    stages = {}
    for block in playbook.get("blocks", []):
        title = str(block.get("title") or "").strip()
        if not title or re.search(r"[a-zA-Z_!！|]", title):
            title = _LABELS.get(block.get("type"), "分析模块")
        stages.setdefault(block.get("stage") or 1, []).append(title)
    if not stages:
        return "请先确认要分析的商品、品类或店铺。"
    lines = [f"第{stage}阶段安排了{'、'.join(stages[stage])}。" for stage in sorted(stages)]
    return "\n".join(lines + ["确认后，点击「运行方案」开始分析。"])


def _plain_lines(text: str) -> str:
    lines = []
    headers = []
    for line in text.splitlines():
        if line.count("|") < 2:
            headers = []
            lines.append(line.strip())
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if all(re.fullmatch(r"[-: ]*", cell) for cell in cells):
            continue
        if not headers and any(c in ("店铺", "平台", "商品", "商品名", "销量", "销售额") for c in cells):
            headers = cells
            continue
        if len(headers) == len(cells):
            cells = [f"{label}为{value or '暂无数据'}" for label, value in zip(headers, cells)]
        lines.append("，".join(cells) + "。")
    return "\n".join(lines).strip()


def sanitize_assistant_reply(reply: str, *, mode: str, playbook: dict | None = None) -> str:
    if mode == "plan" and contains_jargon_or_raw_table(reply):
        return summarize_playbook_plain(playbook or {})
    text = _HEADER.sub("", _FENCE.sub("", reply)).strip()
    text = re.sub(r"[!！]+", "。", text).replace("您", "你")
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27bf\ufe0f\u200d]", "", text)
    if mode == "plan":
        return text or summarize_playbook_plain(playbook or {})
    text = re.sub(r'\{\s*"mode"\s*:.*', "", text)
    text = re.sub(r"\b(?:target|params|readonly_context|current_validation)\.", "", text, flags=re.ASCII)
    text = _TOKEN.sub(lambda m: _LABELS.get(m[0].lower(), "数据查询"), text)
    return _plain_lines(text.replace("`", ""))


_SYSTEM_HELP_RE = re.compile(
    r"咋用|怎么用|不会用|新手|啥是方案|什么是方案|怎么生成方案|对话模式|方案模式|搜索量|缓存|积分|抖音.*(?:评论|评价)"
)


def build_kb_fallback_reply(kb_hits: list[dict], *, chat_mode: str, products: list[dict] | None = None,
                            message: str = "") -> str:
    if not _SYSTEM_HELP_RE.search(message or ""):
        return ""
    paragraphs = []
    for hit in kb_hits:
        if hit.get("namespace") != "system" or float(hit.get("score") or 0.0) < 0.45:
            continue
        content = hit.get("content") or hit.get("text") or ""
        clean = sanitize_assistant_reply(content, mode="chat")
        if not clean or clean in paragraphs:
            continue
        if len(clean) > 240:
            end = clean.rfind("。", 0, 240)
            clean = clean[:end + 1] if end >= 0 else clean[:239] + "…"
        paragraphs.append(clean)
        if len(paragraphs) == 2 or re.search(r"咋用|怎么用|新手|不会用|方案|对话模式", message):
            break
    if paragraphs and chat_mode == "chat" and re.search(r"(?:怎么|如何).*(?:生成|创建|做).*方案", message):
        paragraphs.append("切换到「方案模式」后可以说“先用跨市场热度与搜索量看我的品类，再用市场解析与评价分析变化原因”。请把“我的品类”换成具体名称。")
    return "\n\n".join(paragraphs)
