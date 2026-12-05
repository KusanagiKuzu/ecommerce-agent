from __future__ import annotations

import re
from typing import Any

from app.agents.llm import EVIDENCE_RULES, ModelError, has_tool_markup
from app.agents.parser import load_agent_payload
from app.analysis.listing_optimizer import ListingOptimizer

PLATFORM_RULES = {
    "天猫": "天猫货架电商风格：标题控制在 28–30 字左右并前置核心搜索词与核心属性；卖点突出规格参数、品质细节与使用保障；详情正文分层清晰。",
    "京东": "京东自营/POP 风格：标题强调品牌/品类词、型号规格与核心性能指标；卖点数据化、理性可核验；详情正文突出参数对比与实用场景。",
    "抖音": "抖音商城与短视频带货风格：标题直击痛点与高频场景词；卖点短促有画面感、适合提炼口播痛点与利益点；详情正文节奏紧凑。",
    "小红书": "小红书种草商城风格：标题自然有场景代入感，避免生硬堆砌；卖点注重颜值体验、生活痛点解决与真实细节；详情正文真诚克制。",
    "通用": "国内主流电商通用风格：标题兼顾核心搜索词与差异化卖点；主要卖点条理清楚、可核验；详情正文覆盖痛点场景、核心参数与使用说明。",
}


class ProductListingAgent:
    """商品文案生成 Agent：结合商品事实、目标关键词与研究资料生成文案并输出本地质量评分。"""

    def __init__(self, *, llm_client=None, optimizer: ListingOptimizer | None = None) -> None:
        self.llm_client = llm_client
        self.optimizer = optimizer or ListingOptimizer()

    def run(
        self, state: dict[str, Any], *, research_context: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        context = research_context or {}
        entities = state.get("entities", {})
        keyword = (entities.get("keyword") or context.get("keyword") or "").strip()
        if not (keyword or context.get("product_context") or context.get("listing")):
            return {
                "agent_name": "ProductListingAgent",
                "summary": "请提供商品资料或关键词，也可以引用已有研究项目。",
                "keyword": "",
                "listing": {},
            }

        if self.llm_client is None:
            raise ModelError("未配置真实 LLM，无法生成商品文案。请先配置 DEEPSEEK_API_KEY。")

        platform = state.get("platform") or "通用"
        raw_text = self._generate_raw_listing(state, keyword, platform, context)
        listing = _parse_listing(raw_text)

        evaluation = self.optimizer.evaluate_listing(
            listing=listing,
            keywords=keyword,
            product_description=str(context.get("product_context") or keyword),
            platform=platform,
        )
        enriched_listing = {
            **listing,
            "quality_score": evaluation["quality_score"],
            "keyword_coverage": evaluation["keyword_coverage"],
        }

        return {
            "agent_name": "ProductListingAgent",
            "keyword": keyword,
            "platform": platform,
            "listing": enriched_listing,
            "quality_score": evaluation["quality_score"],
            "keyword_coverage": evaluation["keyword_coverage"],
            "summary": _format_listing_summary(enriched_listing, platform=platform),
            "raw": raw_text,
        }

    def _generate_raw_listing(
        self,
        state: dict[str, Any],
        keyword: str,
        platform: str,
        context: dict[str, Any],
    ) -> str:
        platform_guide = PLATFORM_RULES.get(platform, PLATFORM_RULES["通用"])
        return self.llm_client.generate(
            EVIDENCE_RULES
            + "你是资深电商商品文案专家，为商家撰写合规、高转化、可直接编辑的商品文案。"
            + platform_guide
            + "严格遵守《广告法》，禁止使用「最高级、第一、国家级、顶级、100%有效、根治」等极限违禁词。"
            + "严格区分外部参考资料与用户自身商品事实，缺失的认证、规格、价格和功效保持未知，不自行编造。"
            + "存在上次文案草稿（previous_listing）时，严格按本轮用户修改意见在原稿基础上修订。"
            + "必须返回合法 JSON，包含字段：title（商品标题字符串）、bullets（4到6条核心卖点字符串数组）、"
            + "description（详情正文字符串）、search_terms（推荐后台搜索词/话题标签字符串，以空格分隔）。",
            {
                "request": state.get("user_message") or state.get("message"),
                "keyword": keyword,
                "platform": platform,
                "product_context": context.get("product_context"),
                "research": context.get("sources", []),
                "previous_listing": context.get("listing"),
                "preferences": state.get("preferences", []),
            },
            structured=True,
        )


def _parse_listing(raw: str) -> dict[str, Any]:
    if has_tool_markup(raw):
        raise ModelError("模型未返回完整的商品文案，请重试")

    payload = load_agent_payload(raw)
    if isinstance(payload, dict):
        title = str(payload.get("title") or "").strip()
        raw_bullets = payload.get("bullets") or payload.get("bullet_points")
        bullets = (
            [str(item).strip() for item in raw_bullets if str(item).strip()]
            if isinstance(raw_bullets, list)
            else []
        )
        description = str(payload.get("description") or "").strip()
        search_terms = str(payload.get("search_terms") or "").strip()
        if title and description and 1 <= len(bullets) <= 12:
            return {
                "title": title,
                "bullets": bullets,
                "bullet_points": bullets,
                "description": description,
                "search_terms": search_terms,
            }

    # 文本格式兜底提取（与原版 electric 一致）
    title = _extract_single_line(raw, "Title") or _extract_single_line(raw, "标题")
    description = _extract_single_line(raw, "Description") or _extract_single_line(raw, "详情正文")
    search_terms = _extract_single_line(raw, "Search Terms") or _extract_single_line(raw, "搜索词")
    bullets = _extract_bullets(raw)
    if title and description and 1 <= len(bullets) <= 12:
        return {
            "title": title,
            "bullets": bullets,
            "bullet_points": bullets,
            "description": description,
            "search_terms": search_terms,
        }
    raise ModelError("模型未返回完整的商品文案，请重试")


def _extract_single_line(text: str, label: str) -> str:
    pattern = rf"^\s*(?:\*\*)?{re.escape(label)}\s*[:：](?:\*\*)?\s*(.+)$"
    match = re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE)
    return match.group(1).strip() if match else ""


def _extract_bullets(text: str) -> list[str]:
    marker = re.search(
        r"^\s*(?:\*\*)?(?:Bullet Points|主要卖点|核心卖点)\s*[:：](?:\*\*)?\s*$",
        text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    if not marker:
        return []
    rest = text[marker.end() :]
    next_section = re.search(
        r"^\s*(?:\*\*)?(?:Description|Search Terms|详情正文|搜索词)\s*[:：](?:\*\*)?",
        rest,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    bullet_block = rest[: next_section.start()] if next_section else rest
    bullets: list[str] = []
    for line in bullet_block.splitlines():
        cleaned = re.sub(r"^\s*(?:[-*•]|\d+[.)、])\s*", "", line).strip()
        if cleaned:
            bullets.append(cleaned)
    return bullets[:12]


def _format_listing_summary(listing: dict[str, Any], *, platform: str = "通用") -> str:
    bullets = "\n".join(f"- {item}" for item in listing["bullets"])
    score_info = listing.get("quality_score") or {}
    coverage_info = listing.get("keyword_coverage") or {}
    parts = [
        f"【商品标题 · {platform}】\n{listing['title']}",
        f"【主要卖点】\n{bullets}",
        f"【详情正文】\n{listing['description']}",
    ]
    if listing.get("search_terms"):
        parts.append(f"【推荐搜索词 / 标签】\n{listing['search_terms']}")
    if score_info:
        parts.append(
            f"【文案质量评估】综合得分 {score_info.get('overall_score', 0)} 分（{score_info.get('grade', '-')} 级）"
            f" · 目标词覆盖率 {coverage_info.get('coverage_rate', 0)}%"
        )
    return "\n\n".join(parts)
