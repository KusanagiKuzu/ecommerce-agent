from __future__ import annotations

from typing import Any

from app.agents.llm import EVIDENCE_RULES

AGENT_REGISTRY = [
    {
        "name": "OrchestratorAgent",
        "display_name": "总调度 Agent",
        "role": "理解用户意图、抽取业务实体、在专业子 Agent 与工具执行图之间路由，并维护多轮上下文状态。",
    },
    {
        "name": "ChatGraph",
        "display_name": "流式工具执行图",
        "role": "基于 LangGraph ToolNode 与短期/长期记忆，执行本地 SKU/销量/流量/库存/退款/告警查询及已启用 MCP 工具调用。",
    },
    {
        "name": "OperationsAgent",
        "display_name": "经营诊断子图",
        "role": "按销售下滑、转化率波动、售后退款及库存预警分发给对应诊断节点，输出结构化根因线索、排查项与行动建议。",
    },
    {
        "name": "ProductResearchAgent",
        "display_name": "市场趋势与商品开发 Agent",
        "role": "结合跨平台月度销量、社媒讨论样本、买家评价与关注商品快照，输出推广策略、新品开发洞察与竞品变动报告。",
    },
    {
        "name": "ProductListingAgent",
        "display_name": "商品文案与质量评分 Agent",
        "role": "基于商品事实、目标关键词与研究资料生成多平台标题、卖点、详情正文与搜索热词，并进行多维质量评分与关键词覆盖核验。",
    },
    {
        "name": "MarketQueryAgent",
        "display_name": "外部市场估价与采集 Agent",
        "role": "对接 KlearData 等 MCP 服务，处理多平台商品搜索、费用预估确认与异步采集任务续查。",
    },
]


class AgentStatusAgent:
    """用当前大模型基于真实 Agent 注册表回答系统能力与分工问题。"""

    def __init__(self, *, llm_client) -> None:
        self.llm_client = llm_client

    def run(self, state: dict[str, Any], agents: Any = None) -> dict[str, Any]:
        user_message = state.get("user_message") or state.get("message") or ""
        registry = _normalize_registry(agents) if agents is not None else AGENT_REGISTRY
        answer = self.llm_client.generate(
            _system_prompt(),
            _user_prompt(user_message, registry),
        ).strip()
        return {
            "agent_name": "AgentStatusAgent",
            "summary": answer,
            "agents": registry,
        }


def _normalize_registry(agents: Any) -> list[dict[str, str]]:
    if isinstance(agents, list):
        return agents
    if isinstance(agents, dict):
        return [
            {"name": str(name), "display_name": str(name), "role": str(role)}
            for name, role in agents.items()
        ]
    return AGENT_REGISTRY


def _system_prompt() -> str:
    return (
        EVIDENCE_RULES
        + "你是电商运营台的总调度 Agent。"
        "用户询问当前系统有哪些 Agent、能做什么、如何分工时，"
        "必须只基于提供的 Agent 注册表回答。"
        "用自然中文回答，简洁准确，不要声称系统只有一个通用聊天助手。"
    )


def _user_prompt(user_message: str, registry: list[dict[str, str]]) -> str:
    lines = [
        f"用户问题：{user_message}",
        "",
        "当前 Agent 注册表：",
    ]
    for index, agent in enumerate(registry, start=1):
        display = agent.get("display_name") or agent["name"]
        lines.append(f"{index}. {agent['name']} / {display}：{agent['role']}")
    return "\n".join(lines)
