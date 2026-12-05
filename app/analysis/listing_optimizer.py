"""商品文案本地质量评分与关键词覆盖率评估器（兼容国内主流电商与多语种关键词）。"""
from __future__ import annotations

import re
from typing import Any


class ListingOptimizer:
    """基于商品资料、目标关键词与平台规范，对生成文案进行确定性质量评分与词覆盖分析。"""

    _BANNED_CLAIMS = [
        "国家级",
        "最高级",
        "最佳",
        "第一品牌",
        "全网第一",
        "销量第一",
        "顶级",
        "极致",
        "100%有效",
        "根治",
        "包治",
        "零风险",
        "永久",
        "best",
        "#1",
        "guaranteed",
        "cure",
        "medical",
    ]

    _FEATURE_SIGNALS = [
        "材质",
        "尺寸",
        "重量",
        "容量",
        "续航",
        "功率",
        "静音",
        "便携",
        "可拆洗",
        "防水",
        "透气",
        "升级",
        "场景",
        "人群",
        "规格",
        "售后",
        "portable",
        "rechargeable",
        "quiet",
        "lightweight",
        "durable",
    ]

    _TITLE_TARGET_LEN = {
        "天猫": 30,
        "京东": 45,
        "抖音": 30,
        "小红书": 22,
        "通用": 36,
    }

    def evaluate_listing(
        self,
        *,
        listing: dict[str, Any],
        keywords: str | list[str] | None,
        product_description: str,
        platform: str = "通用",
    ) -> dict[str, Any]:
        normalized_listing = {
            "title": str(listing.get("title") or "").strip(),
            "bullets": [
                str(item).strip()
                for item in (listing.get("bullets") or listing.get("bullet_points") or [])
                if str(item).strip()
            ],
            "description": str(listing.get("description") or "").strip(),
            "search_terms": str(listing.get("search_terms") or "").strip(),
        }
        normalized_keywords = self._normalize_keywords(keywords)
        keyword_coverage = self._build_keyword_coverage(normalized_keywords, normalized_listing)
        quality_score = self._build_quality_score(
            normalized_listing,
            keyword_coverage,
            product_description,
            platform=platform,
        )
        return {
            "listing": normalized_listing,
            "quality_score": quality_score,
            "keyword_coverage": keyword_coverage,
        }

    def _normalize_keywords(self, keywords: str | list[str] | None) -> list[str]:
        if isinstance(keywords, list):
            raw_items = keywords
        else:
            raw_items = re.split(r"[,，、\n;；/]+", keywords or "")

        seen: set[str] = set()
        normalized: list[str] = []
        for item in raw_items:
            cleaned = self._clean_text(str(item))
            if not cleaned:
                continue
            # 纯空格分隔的多个中文短词（如 "便携风扇 静音 桌面"）进一步拆分
            parts = (
                cleaned.split()
                if re.search(r"[\u4e00-\u9fff]", cleaned) and " " in cleaned
                else [cleaned]
            )
            for part in parts:
                key = part.strip().lower()
                if key and key not in seen:
                    seen.add(key)
                    normalized.append(part.strip())
        return normalized[:20]

    def _build_keyword_coverage(
        self, keywords: list[str], listing: dict[str, Any]
    ) -> dict[str, Any]:
        if not keywords:
            return {
                "coverage_rate": 100,
                "total_keywords": 0,
                "covered_keywords": 0,
                "items": [],
                "details": {},
            }

        title = listing["title"].lower()
        bullets = " ".join(listing["bullets"]).lower()
        description = listing["description"].lower()
        search_terms = listing["search_terms"].lower()

        items: list[dict[str, Any]] = []
        covered_score = 0.0
        for raw_kw in keywords:
            keyword = raw_kw.lower()
            locations: list[str] = []
            if keyword in title:
                locations.append("标题")
            if keyword in bullets:
                locations.append("卖点")
            if keyword in description:
                locations.append("详情")
            if search_terms and keyword in search_terms:
                locations.append("搜索词")

            if locations:
                status = "已覆盖"
                covered_score += 1.0
            else:
                tokens = self._keyword_tokens(keyword)
                combined = f"{title} {bullets} {description} {search_terms}"
                matched_tokens = sum(1 for token in tokens if token in combined)
                if tokens and matched_tokens / len(tokens) >= 0.5:
                    status = "部分覆盖"
                    covered_score += 0.5
                    locations = ["分词覆盖"]
                else:
                    status = "未覆盖"

            items.append({"keyword": raw_kw, "status": status, "locations": locations})

        details = {
            item["keyword"]: {
                "covered": item["status"] != "未覆盖",
                "status": item["status"],
                "locations": item["locations"],
            }
            for item in items
        }
        covered_count = sum(1 for item in items if item["status"] != "未覆盖")
        return {
            "coverage_rate": round(covered_score / len(keywords) * 100),
            "total_keywords": len(keywords),
            "covered_keywords": covered_count,
            "items": items,
            "details": details,
        }

    def _build_quality_score(
        self,
        listing: dict[str, Any],
        keyword_coverage: dict[str, Any],
        source_description: str,
        *,
        platform: str = "通用",
    ) -> dict[str, Any]:
        title = listing["title"]
        bullets = listing["bullets"]
        description = listing["description"]
        search_terms = listing["search_terms"]

        title_len = len(title)
        target_len = self._TITLE_TARGET_LEN.get(platform, 36)
        bullet_count = len(bullets)
        desc_len = len(description)
        combined = f"{title} {' '.join(bullets)} {description}".lower()
        banned_hits = [claim for claim in self._BANNED_CLAIMS if claim in combined]

        dimensions = [
            {
                "key": "keyword_coverage",
                "label": "关键词覆盖",
                "score": keyword_coverage["coverage_rate"],
            },
            {
                "key": "title_quality",
                "label": "标题吸引力",
                "score": self._bounded_score(100 - abs(target_len - title_len) * 1.1),
            },
            {
                "key": "readability",
                "label": "可读与节奏",
                "score": self._bounded_score(
                    94 - max(0.0, self._avg_sentence_length(listing) - 42) * 0.9
                ),
            },
            {
                "key": "benefit_clarity",
                "label": "卖点清晰度",
                "score": self._bounded_score(
                    66
                    + min(20, bullet_count * 4)
                    + self._feature_density(f"{source_description} {' '.join(bullets)}")
                ),
            },
            {
                "key": "differentiation",
                "label": "场景差异化",
                "score": self._bounded_score(68 + self._feature_density(combined) * 1.3),
            },
            {
                "key": "compliance",
                "label": "广告法合规",
                "score": self._bounded_score(
                    98 - len(banned_hits) * 22 - (8 if title_len > 80 else 0)
                ),
            },
            {
                "key": "structure",
                "label": "结构完整度",
                "score": self._bounded_score(
                    45 + min(30, bullet_count * 6) + min(25, desc_len / 12)
                ),
            },
            {
                "key": "search_terms",
                "label": "搜索热词适配",
                "score": self._bounded_score(90 if search_terms else 76),
            },
        ]
        overall_score = round(sum(item["score"] for item in dimensions) / len(dimensions))
        dimension_scores = {item["key"]: item["score"] for item in dimensions}
        suggestions: list[str] = []
        if banned_hits:
            suggestions.append(f"请替换潜在违规极限词：{'、'.join(banned_hits)}。")
        missing_kws = [
            item["keyword"]
            for item in keyword_coverage.get("items", [])
            if item.get("status") == "未覆盖"
        ]
        if missing_kws:
            suggestions.append(f"建议在标题或卖点中自然补充未覆盖词：{'、'.join(missing_kws[:5])}。")
        if bullet_count < 4:
            suggestions.append("建议补充至 4–5 条核心卖点，分别覆盖场景痛点、规格参数与售后保障。")
        if not search_terms:
            suggestions.append("建议补充长尾搜索词与场景标签以提升自然搜索曝光。")
        return {
            "overall_score": overall_score,
            "total_score": overall_score,
            "grade": self._grade(overall_score),
            "banned_hits": banned_hits,
            "dimensions": dimensions,
            "dimension_scores": dimension_scores,
            "suggestions": suggestions,
        }

    def _keyword_tokens(self, keyword: str) -> list[str]:
        en_tokens = [t for t in re.findall(r"[a-z0-9]+", keyword) if len(t) >= 2]
        zh_chunks = re.findall(r"[\u4e00-\u9fff]+", keyword)
        zh_tokens: list[str] = []
        for chunk in zh_chunks:
            if len(chunk) <= 2:
                zh_tokens.append(chunk)
            else:
                zh_tokens.extend(chunk[i : i + 2] for i in range(len(chunk) - 1))
        return list(dict.fromkeys([*en_tokens, *zh_tokens]))

    def _feature_density(self, text: str) -> int:
        lower = text.lower()
        numbers_bonus = min(8, len(re.findall(r"\d+(?:\.\d+)?", lower)) * 2)
        signal_bonus = sum(3 for sig in self._FEATURE_SIGNALS if sig in lower)
        return min(24, numbers_bonus + signal_bonus)

    def _avg_sentence_length(self, listing: dict[str, Any]) -> float:
        text = "。".join([listing["title"], *listing["bullets"], listing["description"]])
        sentences = [s.strip() for s in re.split(r"[.!?。！？；;\n]+", text) if s.strip()]
        if not sentences:
            return 0.0
        return sum(len(s) for s in sentences) / len(sentences)

    def _clean_text(self, value: str) -> str:
        return re.sub(r"\s+", " ", str(value or "")).strip()

    def _bounded_score(self, value: float) -> int:
        return max(0, min(100, round(value)))

    def _grade(self, score: int) -> str:
        if score >= 90:
            return "A"
        if score >= 80:
            return "B"
        if score >= 70:
            return "C"
        if score >= 60:
            return "D"
        return "E"
