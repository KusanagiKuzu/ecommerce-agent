from importlib import import_module

_EXPORTS = {
    "AGENT_REGISTRY": "agent_status_agent",
    "AgentStatusAgent": "agent_status_agent",
    "ChatGraph": "chat_graph",
    "ChatTools": "tools",
    "DeepSeekLLMClient": "llm",
    "LLMClient": "llm",
    "MissingLLMClient": "llm",
    "ModelError": "llm",
    "OperationsAgent": "graph",
    "OrchestratorGraph": "orchestrator_graph",
    "ProductListingAgent": "product_listing_agent",
    "ProductResearchAgent": "product_research_agent",
    "StaticLLMClient": "llm",
    "build_llm_client": "llm",
    "build_ops_graph": "graph",
    "classify_intent": "orchestrator_graph",
    "create_chat_tools": "tools",
    "extract_entities": "orchestrator_graph",
}
__all__ = list(_EXPORTS)


def __getattr__(name: str):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{_EXPORTS[name]}", __name__), name)
    globals()[name] = value
    return value
