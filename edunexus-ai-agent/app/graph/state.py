from typing import Any, Literal, TypedDict

from app.schemas.chat import AgentRoute

ShortcutIntent = Literal[
    "action_items",
    "learning_overview",
    "expiring_courses",
    "pending_orders",
    "expiring_coupons",
]


class AgentState(TypedDict, total=False):
    request_id: str
    session_id: str
    user_id: int
    question: str  # 本轮用户问题，独立于旧历史，防止重复加入模型输入。
    history: list[dict[str, Any]]  # 关闭持久摘要时沿用的原文历史列表。
    profile: dict[str, str]
    memory_saved: list[str]
    context_bundle: Any  # ContextBuilder 生成的摘要、事实、状态、近期原文及补查资料。
    route: AgentRoute
    route_reason: str
    shortcut_intent: ShortcutIntent
    answer: str
    params: dict[str, Any]
    error: str
