from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.llm import EVIDENCE_RULES, LLMClient, ModelError, has_tool_markup
from app.agents.parser import parse_agent_response
from app.agents.types import AgentResult, OpsGraphState

SALES_ALERTS = {"sales", "sales_drop", "sales_declining_3d"}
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


def _system_prompt(agent_name: str) -> str:
    json_contract = (
        "只返回紧凑 JSON，不要 Markdown，不要额外解释。"
        "字段必须为：summary(最多120字), root_causes(最多3条), "
        "diagnostic_checks(最多4条), recommended_actions(最多4条), "
        "priority(1/2/3), immediate_action_required(boolean)。"
        "用条件语气描述尚未验证的原因，建议动作必须具体到可核查项。"
    )
    if agent_name == "sales_agent":
        return (
            EVIDENCE_RULES
            + "你是电商销售监控 Agent。"
            "基于 SKU 的日销量、销售额、近7日/14日均销量及日环比趋势复盘销售表现与下滑原因。"
            "异常说明必须引用实际销量、均值或环比幅度。"
            "可能原因优先从流量承接变化、价格与促销活动变更、库存状态、关注商品调价促销中排查。"
            + json_contract
        )
    if agent_name == "traffic_agent":
        return (
            EVIDENCE_RULES
            + "你是电商流量与转化诊断 Agent。"
            "基于访客数、成交订单数、当日转化率与历史基准转化率解释转化异常。"
            "可能原因优先从进店词/人群精准度变化、主图/详情页调整、优惠机制结束或关注商品变动中排查。"
            + json_contract
        )
    if agent_name == "refund_agent":
        return (
            EVIDENCE_RULES
            + "你是电商售后与评价质量诊断 Agent。"
            "结合退款订单数、退款率基准及近期真实买家评价拆解退款与差评线索，严格区分已知买家反馈与待核查原因。"
            + json_contract
        )
    if agent_name == "inventory_agent":
        return (
            EVIDENCE_RULES
            + "你是电商库存管家 Agent。"
            "依据当前可售库存、可售天数及近7日均销量判断断货与周转风险，指出补货或控流前需核查的仓配与在途信息。"
            + json_contract
        )
    return (
        EVIDENCE_RULES
        + "你是电商推广投放诊断 Agent。"
        "结合曝光、点击、花费与成交转化效率分析投放异常并给出调优动作。"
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
                    f"【{headings.get(item['alert_type'], '经营异常')}】{item['summary']}",
                ]
            )
            for key, label in (
                ("root_causes", "原因线索"),
                ("diagnostic_checks", "排查项"),
                ("recommended_actions", "建议动作"),
            ):
                if item.get(key):
                    lines.extend([label, *(f"- {entry}" for entry in item[key])])
        return {"report": "\n".join(lines), "diagnoses": diagnoses}
