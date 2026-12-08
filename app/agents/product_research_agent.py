from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from app.agents.llm import EVIDENCE_RULES, ModelError, has_tool_markup
from app.analysis.research import development_report, research_summary
from app.db.models import Evidence

_BEIJING_TZ = timezone(timedelta(hours=8))
_PLATFORM_CN = {
    "tmall": "天猫",
    "taobao": "淘宝",
    "jd": "京东",
    "douyin": "抖音",
    "pdd": "拼多多",
    "xhs": "小红书",
    "amazon": "亚马逊",
    "shopee": "Shopee",
}
_FIELD_CN = {
    "title": "标题",
    "price": "价格",
    "promotion": "促销",
    "main_image": "主图",
    "selling_points": "卖点与服务保障",
    "sales": "累计销量",
    "good_ratio": "好评率",
    "shop_name": "所属店铺",
    "stock": "参考库存",
    "sku_summary": "款式与价格带",
    "delivery_from": "发货地",
}
_ORPHAN_REF_RE = re.compile(r"\s*\[\s*\d+\s*\]")


def _fmt_time(value: Any) -> str:
    if isinstance(value, datetime):
        dt = value.astimezone(_BEIJING_TZ) if value.tzinfo else value
        return dt.strftime("%Y-%m-%d %H:%M")
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo:
            dt = dt.astimezone(_BEIJING_TZ)
        return dt.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return text[:16]


def _friendly_error(err: Any) -> str | None:
    text = str(err or "").strip()
    if not text:
        return None
    low = text.lower()
    if "insufficient_credits" in low or "402" in low:
        return "最近一次自动采集未成功（外部数据源暂不可用）"
    if "timeout" in low:
        return "最近一次自动采集超时"
    return "最近一次自动采集未返回完整信息"


def _sanitize_competitor_evidence(evidence: dict[str, Any]) -> dict[str, Any]:
    """把内部数据库字段转换为纯中文业务信息，避免模型在报告中照搬英文代码字段名。"""
    if "watch" not in evidence and "history" not in evidence:
        return evidence
    watch = evidence.get("watch") or {}
    history = evidence.get("history") or []
    clean_watch = {
        "商品名称": watch.get("name") or "关注商品",
        "商品类型": watch.get("product_type") or "",
        "所属平台": _PLATFORM_CN.get(str(watch.get("platform") or "").lower(), watch.get("platform") or ""),
        "监控状态": "关注中" if watch.get("active", True) else "已暂停",
    }
    err_note = _friendly_error(watch.get("last_error"))
    if err_note:
        clean_watch["采集状态提示"] = err_note

    clean_history = []
    for idx, snap in enumerate(history, 1):
        fields_cn = {
            _FIELD_CN.get(k, k): v
            for k, v in (snap.get("fields") or {}).items()
            if v not in (None, "", [])
        }
        changes_cn = {
            _FIELD_CN.get(k, k): {
                "上次": v.get("before") if isinstance(v, dict) else None,
                "本次": v.get("after") if isinstance(v, dict) else v,
            }
            for k, v in (snap.get("changes") or {}).items()
        }
        compared_cn = [_FIELD_CN.get(k, k) for k in (snap.get("compared_fields") or [])]
        clean_history.append(
            {
                "记录序号": f"第 {len(history) - idx + 1} 次采集",
                "采集时间": _fmt_time(snap.get("captured_at")),
                "已采集到的内容": fields_cn,
                "本次可对比项目": compared_cn,
                "发生变化的项": changes_cn if changes_cn else "无变化",
            }
        )
    return {
        "关注商品": clean_watch,
        "历史采集记录": clean_history,
        "重点关注维度": ["标题", "价格", "促销", "主图", "卖点"],
    }


def research_context(
    db, research, *, report_kind: str | None = None
) -> dict[str, Any]:
    rows = db.scalars(
        select(Evidence).where(Evidence.research_id == research.id).order_by(Evidence.id)
    )
    items = [
        source
        for source in research_summary(rows)
        if (
            source["data"]
            and source["kind"] != "categories"
            and (source["kind"] != "monthly" or source["data"]["points"])
            and (source["kind"] != "ranking" or source["data"]["items"])
            and (source["kind"] != "social" or source["data"]["sample_posts"])
        )
    ]
    effective_kind = report_kind or research.kind or "market"
    return {"keyword": research.topic, "kind": effective_kind, "sources": items}


class ProductResearchAgent:
    """市场趋势、商品开发与竞品动态研究 Agent。"""

    def __init__(self, *, llm_client, mcp_research_service: Any = None) -> None:
        self.llm_client = llm_client
        self.mcp_research_service = mcp_research_service

    def run(
        self, state: dict[str, Any], *, research_context: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        context = research_context or {}
        items = context.get("sources") or []
        if not items:
            return {
                "agent_name": "ProductResearchAgent",
                "summary": "请先添加有结果的市场数据资料。",
                "evidence": [],
                "actions": [],
                "sources": [],
                "raw": {},
            }

        topic = context.get("keyword") or state.get("entities", {}).get("keyword") or ""
        if context.get("kind") == "consumer":
            result = development_report(self.llm_client, topic, items)
        else:
            result = {
                "report": self.llm_client.generate(
                    EVIDENCE_RULES
                    + "分析各平台月销量、讨论样本变化和增长词，提出推广优先顺序与选词建议。"
                    "保留平台名称和统计月份。只在有数据支撑时描述爆发期、低谷期和竞争强度。"
                    "搜索样本不代表平台全量讨论，点赞评论不等于销量。",
                    {
                        "topic": topic,
                        "question": state.get("user_message") or state.get("message"),
                        "sources": items,
                    },
                )
            }
        summary = _report_text(result["report"])
        return {
            "agent_name": "ProductResearchAgent",
            "keyword": topic,
            "summary": summary,
            "evidence": [f"{item['ref']}（{_PLATFORM_CN.get(str(item.get('platform', '')).lower(), item.get('platform', '市场数据'))}）" for item in items[:6]],
            "actions": [],
            "sources": items,
            "raw": result,
        }

    def analyze_competitors(self, evidence: dict[str, Any], *, group: bool = False) -> str:
        clean_data = _sanitize_competitor_evidence(evidence)
        if group:
            task = (
                "请用通俗直观、极简干练的中文，按商品类型汇总关注商品的价格、促销、主图、标题和卖点变化。"
                "严格按以下三个 Markdown 二级标题输出，禁止长篇大论与重复废话：\n"
                "## 核心结论\n用 1~2 句话（不超过 60 字）点明最核心的整体变动趋势。\n"
                "## 各维度变化\n用短列表逐条列出（每条格式 `- 维度或商品：具体变化`，单条不超过 35 字；未采集到的维度合并为 1 条简洁说明，不要逐项重复）。\n"
                "## 运营建议\n给出 2~4 条可直接执行的动作（每条格式 `- 价格监控：具体做法`，用具体动作短语做开头，不要机械写“建议重点：”，单条不超过 35 字）。\n"
                "严禁编造未采集到的变化，严禁出现任何代码字段名、技术报错词或计费词。"
            )
        else:
            task = (
                "请用通俗直观、极简干练的中文，总结这款关注商品历次采集到的标题、价格、促销、主图和卖点变化。"
                "严格按以下三个 Markdown 二级标题输出，禁止长篇大论与重复废话：\n"
                "## 核心结论\n用 1~2 句话（不超过 60 字）总结当前监控状态与最关键变化。\n"
                "## 各维度对比\n用短列表逐条列出（每条格式 `- 维度名：对比结论`，单条不超过 35 字；未采集到的维度合并为 1 条简洁说明）。\n"
                "## 运营建议\n给出 2~3 条可直接执行的动作（每条格式 `- 补全监控：具体做法`，用具体动作短语做开头，不要机械写“建议重点：”，单条不超过 35 字）。\n"
                "严禁编造变化，严禁提及任何代码字段名、技术报错词或计费词。"
            )
        return _report_text(
            self.llm_client.generate(
                EVIDENCE_RULES + task,
                clean_data,
            )
        )


def _report_text(report: str) -> str:
    if has_tool_markup(report):
        raise ModelError("研究助手未生成可显示的报告，请重试")
    return _ORPHAN_REF_RE.sub("", str(report or "")).strip()
