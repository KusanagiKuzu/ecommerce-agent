from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.agents.llm import EVIDENCE_RULES, ModelError, has_tool_markup
from app.analysis.research import development_report, research_summary
from app.db.models import Evidence


def research_context(db, research) -> dict[str, Any]:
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
    return {"keyword": research.topic, "kind": research.kind, "sources": items}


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
                "summary": "请先添加有结果的市场数据或 MCP 资料。",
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
                    "根据实际资料调整分析范围，标明所用 MCP 连接与工具。"
                    "保留平台数据口径和时间。只在有支撑时描述爆发期、低谷期和竞争强度。"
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
            "evidence": [f"{item['ref']}（{item.get('platform', 'MCP')} · {item['kind']}）" for item in items[:6]],
            "actions": [],
            "sources": items,
            "raw": result,
        }

    def analyze_competitors(self, evidence: dict[str, Any], *, group: bool = False) -> str:
        if group:
            task = (
                "按商品类型汇总关注商品的价格、促销、主图和卖点变化。"
                "用样本快照 ID 支持结论，明细为样本且汇总使用所选周期内的全部快照。"
                "先说明采集和可比较的覆盖范围，再给出有证据的行动建议。"
            )
        else:
            task = "按关注商品的快照 ID 引用价格、促销、主图和卖点的变化，给出可核查的行动建议。"
        return _report_text(
            self.llm_client.generate(
                EVIDENCE_RULES
                + task
                + "使用「关注商品」或「相关商品」称呼分析对象。分别说明缺少的字段和已比较但未观察到变化的字段。",
                evidence,
            )
        )


def _report_text(report: str) -> str:
    if has_tool_markup(report):
        raise ModelError("研究 Agent 未生成可显示的报告，请重试")
    return report
