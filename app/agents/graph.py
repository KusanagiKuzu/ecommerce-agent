from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.llm import EVIDENCE_RULES, LLMClient, ModelError, has_tool_markup
from app.agents.parser import parse_agent_response
from app.agents.types import AgentResult, OpsGraphState

SALES_ALERTS = {"orders_drop", "sales", "sales_drop", "sales_declining_3d"}
TRAFFIC_ALERTS = {"conversion", "traffic_drop"}
REFUND_ALERTS = {"refund_rate", "quality_risk"}
INVENTORY_ALERTS = {"stock", "inventory_below_safety", "inventory_below_replenishment"}
ADS_ALERTS = {"acos_high", "clicks_without_orders", "ad_spend_increasing_without_orders_growth"}

AGENT_NAMES = (
    "sales_agent",
    "traffic_agent",
    "refund_agent",
    "inventory_agent",
    "ads_agent",
)


def _noop_sync(_state: OpsGraphState) -> str:
    return "local"


def build_ops_graph(
    *,
    llm_client: LLMClient,
    sync_hook: Callable[[OpsGraphState], str] | None = None,
):
    hook = sync_hook or _noop_sync
    graph = StateGraph(OpsGraphState)
    graph.add_node("load_context", _load_context)
    graph.add_node("route_alert", _route_alert)
    for name in AGENT_NAMES:
        graph.add_node(name, _agent_node(name, llm_client))
    graph.add_node("summarize_recommendation", _summarize_recommendation)
    graph.add_node("sync_output", _sync_node(hook))

    graph.add_edge(START, "load_context")
    graph.add_edge("load_context", "route_alert")
    graph.add_conditional_edges(
        "route_alert",
        _route_name,
        {name: name for name in AGENT_NAMES},
    )
    for name in AGENT_NAMES:
        graph.add_edge(name, "summarize_recommendation")
    graph.add_edge("summarize_recommendation", "sync_output")
    graph.add_edge("sync_output", END)
    return graph.compile()


def _load_context(state: OpsGraphState) -> dict:
    severity = state.get("severity", "medium")
    if severity not in {"low", "medium", "high"}:
        severity = "medium"
    return {
        "severity": severity,
        "errors": list(state.get("errors", [])),
    }


def _route_alert(_state: OpsGraphState) -> dict:
    return {}


def _route_name(state: OpsGraphState) -> str:
    alert_type = state.get("alert_type", "sales")
    if alert_type in TRAFFIC_ALERTS:
        return "traffic_agent"
    if alert_type in REFUND_ALERTS:
        return "refund_agent"
    if alert_type in INVENTORY_ALERTS:
        return "inventory_agent"
    if alert_type in ADS_ALERTS:
        return "ads_agent"
    if alert_type in SALES_ALERTS:
        return "sales_agent"
    return "sales_agent"


def _agent_node(agent_name: str, llm_client: LLMClient):
    def run(state: OpsGraphState) -> dict:
        severity = state.get("severity", "medium")
        if severity not in {"low", "medium", "high"}:
            severity = "medium"
        payload = state.get("evidence") or {
            "run_date": state.get("run_date", ""),
            "store": state.get("store", ""),
            "sku": state.get("sku", ""),
            "alert_type": state.get("alert_type", ""),
            "severity": severity,
            "rule_context": state.get("rule_context", {}),
            "metrics": state.get("metrics", {}),
            "history": state.get("history", []),
        }
        try:
            raw = llm_client.generate(
                _system_prompt(agent_name),
                payload,
                structured=True,
            )
        except ModelError:
            raise
        except Exception:
            raw = ""

        parsed = (
            parse_agent_response("", severity=severity)
            if has_tool_markup(raw)
            else parse_agent_response(raw, severity=severity)
        )
        result = AgentResult(
            agent_name=agent_name,
            alert_type=state.get("alert_type", ""),
            abnormal=True,
            summary=parsed["summary"],
            root_causes=parsed["root_causes"],
            possible_causes=parsed["possible_causes"],
            diagnostic_checks=parsed["diagnostic_checks"],
            recommended_actions=parsed["recommended_actions"],
            priority=parsed["priority"],
            immediate_action_required=parsed["immediate_action_required"],
            severity=severity,
        )
        return {"agent_result": result.model_dump()}

    return run


def _summarize_recommendation(state: OpsGraphState) -> dict:
    if state.get("agent_result"):
        return {}
    severity = state.get("severity", "medium")
    if severity not in {"low", "medium", "high"}:
        severity = "medium"
    return {
        "agent_result": AgentResult(
            agent_name="fallback_agent",
            alert_type=state.get("alert_type", ""),
            abnormal=True,
            summary="Agent 未生成真实分析结果。",
            root_causes=[],
            possible_causes=[],
            diagnostic_checks=[],
            recommended_actions=[],
            priority=2,
            immediate_action_required=severity == "high",
            severity=severity,
        ).model_dump()
    }


def _sync_node(sync_hook: Callable[[OpsGraphState], str]):
    def run(state: OpsGraphState) -> dict:
        try:
            status = sync_hook(state)
            return {"sync_status": status}
        except Exception as exc:
            return {
                "sync_status": "failed",
                "errors": [*state.get("errors", []), str(exc)],
            }

    return run


PLAIN_DIAGNOSIS_RULES = (
    "用通俗易懂、自然直接的中文输出，面向普通店铺运营人员，不要堆砌晦涩黑话或生硬术语"
    "（例如尽量用「商品」或直接写商品名代替生硬的 SKU，用「减少广告投放/暂停推广」代替「控流」，"
    "用「核对已下单在路上的货」代替「核查在途缺口」）。"
    "只基于提供的经营数据分析，采用程序给出的统计数值，不自行重算，不编造未出现的数据。"
    "严禁在正文中输出 [1]、[2]、[日报...] 等孤立的来源编号或引用方括号。"
)
_ORPHAN_CITATION_RE = re.compile(r"\s*\[\s*(?:\d+|日报[^\]]*)\s*\]")


def _clean_diag_text(text: Any) -> str:
    return _ORPHAN_CITATION_RE.sub("", str(text or "")).strip()


def _system_prompt(agent_name: str) -> str:
    json_contract = (
        "只返回紧凑 JSON，不要 Markdown，不要额外解释。"
        "字段必须为：summary(最多120字，一句话说清核心问题和涉及商品), root_causes(最多3条，每条写清店铺/商品和可能原因), "
        "diagnostic_checks(最多4条，写清具体去后台查什么), recommended_actions(最多4条，给出小白也能照着做的具体动作), "
        "priority(1/2/3), immediate_action_required(boolean)。"
        "尚未确认的原因用「可能」「需核实」等严谨语气表达。"
    )
    if agent_name == "sales_agent":
        return (
            PLAIN_DIAGNOSIS_RULES
            + "你是电商销售分析助手。"
            "基于商品的日销量、销售额、近7日均销量及环比变化，通俗说明销售下滑原因与处理建议。"
            "异常说明需引用实际销量、均值或变化幅度，原因优先从流量、价格活动、库存和竞品变化中排查。"
            + json_contract
        )
    if agent_name == "traffic_agent":
        return (
            PLAIN_DIAGNOSIS_RULES
            + "你是电商流量与转化分析助手。"
            "基于访客数、订单数、当日转化率与历史基准，通俗解释为什么进店人数或下单转化变差。"
            "原因优先从搜索词/人群精准度、主图详情页改动、优惠结束或竞品降价中排查。"
            + json_contract
        )
    if agent_name == "refund_agent":
        return (
            PLAIN_DIAGNOSIS_RULES
            + "你是电商售后与评价分析助手。"
            "结合退款数、退款率基准及近期真实买家评价，通俗拆解退货变多的原因，明确区分买家已反馈的问题和待核查原因。"
            + json_contract
        )
    if agent_name == "inventory_agent":
        return (
            PLAIN_DIAGNOSIS_RULES
            + "你是电商库存补货助手。"
            "依据当前可售库存、预计可售天数及近7日日均销量，通俗说明哪些商品快断货、是否需要立刻补货或调货，以及补货前先核对哪些仓库与发货进度。"
            + json_contract
        )
    return (
        PLAIN_DIAGNOSIS_RULES
        + "你是电商广告投放分析助手。"
        "结合广告花费、销售额和投入产出比，通俗说明哪些商品广告偏贵或正在亏钱，并给出直接可执行的预算调整建议。"
        + json_contract
    )


class OperationsAgent:
    """统一经营异常诊断入口：支持单条告警任务诊断与整份日报复盘。"""

    def __init__(self, *, llm_client: LLMClient) -> None:
        self.llm_client = llm_client
        self.graph = build_ops_graph(llm_client=llm_client)

    def diagnose_alert(
        self,
        *,
        run_date: str,
        alert_id: int,
        store: str,
        sku: str,
        alert_type: str,
        severity: str,
        metrics: dict[str, Any],
        rule_context: dict[str, Any] | None = None,
        history: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        state = self.graph.invoke(
            {
                "run_date": run_date,
                "alert_id": alert_id,
                "store": store,
                "sku": sku,
                "alert_type": alert_type,
                "severity": severity,
                "metrics": metrics,
                "history": history or [],
                "rule_context": rule_context or {},
            }
        )
        return state["agent_result"]

    def run(self, report: dict[str, Any], *, question: str = "", sku: str | None = None) -> dict[str, Any]:
        matches = [
            row
            for row in report.get("metrics", [])
            if not sku or row["sku"].casefold() == sku.casefold()
        ]
        if not matches:
            return {"report": "所选日报中没有对应的 SKU 经营数据。", "diagnoses": []}

        alerts = [
            row
            for row in report.get("alerts", [])
            if not sku or row["sku"].casefold() == sku.casefold()
        ]
        by_type = dict.fromkeys(alert["code"] for alert in alerts) or {"sales": None}
        diagnoses: list[dict[str, Any]] = []
        for code in by_type:
            selected = [row for row in alerts if row["code"] == code]
            keys = {(row["store"], row["sku"]) for row in selected}
            metrics = [
                row for row in matches if not keys or (row["store"], row["sku"]) in keys
            ]
            severity = (
                "high"
                if (code == "stock" and any(row.get("stock") == 0 for row in selected))
                or any(row.get("severity") == "high" for row in selected)
                else "medium"
            )
            evidence = {
                "ref": f"日报{report['day']}",
                "question": question,
                "summary": report["summary"],
                "metrics": metrics[:60],
                "alerts": selected[:40],
                "total_alerts": len(selected),
                "competitor_changes": report.get("competitor_changes", [])[:15],
            }
            result = self.graph.invoke(
                {
                    "run_date": str(report["day"]),
                    "alert_type": code,
                    "severity": severity,
                    "evidence": evidence,
                }
            )
            agent_result = result["agent_result"]
            if agent_result["summary"] == "Agent 未返回可解析的真实分析结果。" and len(by_type) == 1:
                raise ModelError("经营诊断 Agent 未返回可解析的分析")
            diagnoses.append(agent_result)

        diagnoses.sort(
            key=lambda item: (item["priority"], not item["immediate_action_required"])
        )
        headings = {
            "sales": "销售复盘",
            "orders_drop": "订单下降",
            "sales_drop": "销量骤降",
            "sales_declining_3d": "连续销量下滑",
            "conversion": "转化率下滑",
            "refund_rate": "退款率上升",
            "stock": "库存不足",
        }
        lines = [f"【{report['day']} 经营诊断】"]
        for item in diagnoses:
            lines.extend(
                [
                    "",
                    f"【{headings.get(item['alert_type'], '经营异常')}】{_clean_diag_text(item['summary'])}",
                ]
            )
            for key, label in (
                ("root_causes", "原因线索"),
                ("diagnostic_checks", "排查项"),
                ("recommended_actions", "建议动作"),
            ):
                if item.get(key):
                    lines.extend([label, *(f"- {_clean_diag_text(entry)}" for entry in item[key])])
        return {"report": "\n".join(lines), "diagnoses": diagnoses}
