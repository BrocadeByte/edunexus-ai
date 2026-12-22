from typing import Any

from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph

from app.core.config import Settings, get_settings
from app.graph.single_route import AgentNode, RouteNode
from app.graph.prompts import TECHNICAL_RESPONSE_PROMPT
from app.graph.routing import (
    FALLBACK_RULES,
    SHORTCUT_RULES,
    match_shortcut,
    rule_route,
    shortcut_intent,
)
from app.graph.state import AgentState
from app.memory.budget import BudgetedModel, ContextBudget
from app.tools.governance import ToolExecutor


__all__ = [
    "FALLBACK_RULES",
    "SHORTCUT_RULES",
    "TECHNICAL_RESPONSE_PROMPT",
    "build_graph",
    "match_shortcut",
    "rule_route",
    "shortcut_intent",
]


AGENTS = ("recommend", "consult", "knowledge", "buy", "general")


def build_graph(
    settings: Settings | None = None,
    model: Any | None = None,
    tool_executor: ToolExecutor | None = None,
    confirmation_service: Any | None = None,
):
    """构建单路由图：每次请求只选择并执行一个专属 Agent。"""
    settings = settings or get_settings()
    if model is None and settings.model_api_key:
        model = ChatOpenAI(
            model=settings.chat_model,
            api_key=settings.model_api_key,
            base_url=settings.model_base_url,
            temperature=settings.model_temperature,
            max_tokens=settings.context_output_reserved_tokens,
            stream_usage=settings.model_stream_usage,
        )
    if model is not None and not isinstance(model, BudgetedModel):
        # 工具结果会继续扩大上下文，每个模型节点都通过统一预算包装器调用。
        model = BudgetedModel(model, ContextBudget(settings))
    if tool_executor is not None:
        tool_executor.read_singleflight_enabled = settings.read_tool_singleflight_enabled
        if settings.context_memory_enabled:
            # 只注册工具定义；查询范围由 ChatService 注入的当前会话补查器决定。
            from app.memory.retrieval import history_tool_spec

            try:
                tool_executor.registry.require("recall_history")
            except ValueError:
                tool_executor.registry.register(history_tool_spec())

    workflow = StateGraph(AgentState)
    workflow.add_node(
        "route",
        RouteNode(
            model.for_node("route") if model else None,
            match_shortcut,
            rule_route,
        ),
    )
    for agent in AGENTS:
        workflow.add_node(
            agent,
            AgentNode(
                agent,
                settings,
                model.for_node(agent) if model else None,
                tool_executor,
                confirmation_service,
            ),
        )
    workflow.add_edge(START, "route")
    workflow.add_conditional_edges(
        "route", lambda state: state["route"], {agent: agent for agent in AGENTS}
    )
    for agent in AGENTS:
        workflow.add_edge(agent, END)
    return workflow.compile()
