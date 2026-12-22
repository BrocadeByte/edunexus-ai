import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.graph.state import ShortcutIntent
from app.schemas.chat import AgentRoute, RouteResult


@dataclass(frozen=True)
class ShortcutRule:
    rule_id: str
    intent: ShortcutIntent
    patterns: tuple[re.Pattern[str], ...]


@dataclass(frozen=True)
class ShortcutMatch:
    rule_id: str
    intent: ShortcutIntent


@dataclass(frozen=True)
class ConservativeRouteRule:
    rule_id: str
    resolver: Callable[[str, list[dict[str, Any]] | None], AgentRoute | None]


# 将规则表达式预编译为正则模式元组。
def _patterns(*values: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(value) for value in values)


SHORTCUT_RULES = (
    ShortcutRule(
        rule_id="shortcut.action_items.v1",
        intent="action_items",
        patterns=_patterns(
            r"(?:请|帮我|麻烦)?(?:看看|查看|查一下|查|查询|告诉我)?"
            r"(?:今天我该做什么|今日待办|今天待办|我的待办)(?:有哪些|是什么|吗)?",
            r"(?:请|帮我|麻烦)?(?:看看|查看|查一下|查|查询|告诉我)?"
            r"(?:今天|我今天)?要处理什么",
        ),
    ),
    ShortcutRule(
        rule_id="shortcut.learning_overview.v1",
        intent="learning_overview",
        patterns=_patterns(
            r"(?:我)?(?:想知道|想看看|看看|查看|查一下|查|查询)?"
            r"(?:我)?最近(?:在)?学什么(?:课程)?",
        ),
    ),
    ShortcutRule(
        rule_id="shortcut.expiring_courses.v1",
        intent="expiring_courses",
        patterns=_patterns(
            r"(?:请|帮我)?(?:看看|查看|查一下|查|查询|告诉我)?"
            r"(?:哪些)?(?:课程|课)(?:快|快要|即将)过期",
            r"(?:请|帮我)?(?:看看|查看|查一下|查|查询|告诉我)?"
            r"即将过期的(?:课程|课)",
            r"(?:我)?有没有(?:课程|课)(?:快|快要|即将)过期",
        ),
    ),
    ShortcutRule(
        rule_id="shortcut.pending_orders.v1",
        intent="pending_orders",
        patterns=_patterns(
            r"(?:请|帮我)?(?:看看|查看|查一下|查|查询|告诉我)?"
            r"(?:我有哪些|有哪些|我的)?(?:待支付|未支付)订单(?:吗)?",
        ),
    ),
    ShortcutRule(
        rule_id="shortcut.expiring_coupons.v1",
        intent="expiring_coupons",
        patterns=_patterns(
            r"(?:请|帮我)?(?:看看|查看|查一下|查|查询|告诉我)?"
            r"(?:哪些)?优惠券(?:快|快要|即将)过期",
            r"(?:请|帮我)?(?:看看|查看|查一下|查|查询|告诉我)?"
            r"即将过期的优惠券",
            r"(?:我)?有临期优惠券(?:吗)?",
        ),
    ),
)

TECHNICAL_TERMS = (
    "幂等",
    "权限控制",
    "鉴权",
    "redis",
    "java",
    "python",
    "spring",
    "bigdecimal",
    "微服务",
    "数据库",
    "mysql",
    "sql",
    "事务",
    "并发",
    "线程",
    "缓存",
    "消息队列",
    "kafka",
    "算法",
    "接口",
    "api",
    "分布式",
    "锁",
    "索引",
    "jvm",
    "垃圾回收",
    "docker",
    "kubernetes",
    "oauth",
    "jwt",
    "rest",
    "设计模式",
    "最终一致性",
    "数据结构",
    "精度",
    "推荐系统",
    "推荐算法",
)

FOLLOW_UP_KEYWORDS = (
    "刚才",
    "上面",
    "上一",
    "前面",
    "其中",
    "这些",
    "它们",
    "这个",
    "那个",
    "那门",
    "继续",
    "再说说",
)

NEGATED_ACTION_PATTERNS = (
    r"不要(?:再)?(?:看|查|查询|查看|管|讨论|介绍|推荐|解释|购买|买)",
    r"不用(?:再)?(?:看|查|查询|查看|管|讨论|介绍|推荐|解释|购买|买)",
    r"不需要(?:再)?(?:看|查|查询|查看|管|讨论|介绍|推荐|解释|购买|买)",
    r"不想(?:再)?(?:看|查|查询|查看|管|讨论|介绍|推荐|解释|购买|买)",
    r"别(?:再)?(?:看|查|查询|查看|管|讨论|介绍|推荐|解释|购买|买)",
    r"不是(?:要|想)(?:看|查|查询|查看|管|讨论|介绍|推荐|解释|购买|买)",
)

VALID_ROUTES = {"recommend", "consult", "knowledge", "buy", "general"}

SHORTCUT_TO_TOOL = {
    "action_items": "query_my_action_items",
    "learning_overview": "query_learning_overview",
    "expiring_courses": "query_learning_overview",
    "pending_orders": "query_pending_orders",
    "expiring_coupons": "query_expiring_coupons",
}

def _active_question_text(question: str) -> str:
    """Remove clauses that explicitly reject an intent before scoring the request."""
    normalized = question.strip().lower()
    clauses = re.split(r"[，,。；;！？!?]|但是|不过|而是|只是|只想", normalized)
    active_clauses = [
        clause.strip()
        for clause in clauses
        if clause.strip()
        and not any(re.search(pattern, clause) for pattern in NEGATED_ACTION_PATTERNS)
    ]
    return " ".join(active_clauses)


# 根据追问关键词判断当前问题是否需要承接历史话题。
def _is_contextual_follow_up(question: str) -> bool:
    normalized = question.strip().lower()
    return any(keyword in normalized for keyword in FOLLOW_UP_KEYWORDS)


def _history_route(history: list[dict[str, Any]] | None) -> AgentRoute | None:
    """Find the latest explicit or inferable non-general route in recent history."""
    for item in reversed(history or []):
        explicit_route = item.get("route") or item.get("agent") or item.get("agent_type")
        if explicit_route in VALID_ROUTES and explicit_route != "general":
            return explicit_route
        if item.get("role") != "user" or not item.get("content"):
            continue
        inferred = rule_route(str(item["content"]))
        if inferred.agent != "general":
            return inferred.agent
    return None


# 判断文本是否包含给定关键词集合中的任意一项。
def _has_any(text: str, values: tuple[str, ...]) -> bool:
    return any(value in text for value in values)


# 仅在识别到上下文追问时尝试沿用历史路由。
def _resolve_history_follow_up(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    if not _is_contextual_follow_up(text):
        return None
    return _history_route(history)


# 识别课程或学习方向推荐意图，并排除推荐系统、推荐算法等技术话题。
def _resolve_recommend_request(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    del history
    if _has_any(text, ("推荐系统", "推荐算法")):
        return None
    course_context = _has_any(
        text,
        ("课程", "这门课", "那门课", "课", "学习方向", "学习路线", "技术方向"),
    )
    if "推荐" in text and course_context:
        return "recommend"
    if _has_any(text, ("选课", "学什么", "哪门课", "哪个课程")):
        return "recommend"
    return None


# 识别课程适配判断及多门课程比较意图，命中时交由推荐 Agent 处理。
def _resolve_course_selection(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    del history
    course_context = _has_any(
        text,
        ("课程", "这门课", "那门课", "课", "学习方向", "学习路线", "技术方向"),
    )
    if course_context and _has_any(text, ("适合", "哪个好", "更适合", "更值得")):
        return "recommend"
    course_mentions = sum(
        text.count(value) for value in ("课程", "这门课", "那门课")
    )
    if course_mentions >= 2 and _has_any(text, ("对比", "比较", "区别", "差异")):
        return "recommend"
    return None


# 将包含原理、架构、源码等高置信度技术意图的问题路由到知识 Agent。
def _resolve_high_precision_knowledge(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    del history
    if _has_any(
        text,
        (
            "原理",
            "架构",
            "怎么实现",
            "如何实现",
            "幂等",
            "底层",
            "源码",
            "怎么设计",
            "如何设计",
            "怎么保证",
            "如何保证",
            "最终一致性",
        ),
    ):
        return "knowledge"
    return None


# 同时匹配技术术语和解释意图，避免仅凭宽泛关键词触发知识路由。
def _resolve_technical_explanation(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    del history
    has_technical_term = _has_any(text, TECHNICAL_TERMS)
    has_explanatory_intent = _has_any(
        text,
        ("解释", "什么是", "是什么", "为什么", "机制", "设计", "区别", "差异", "如何", "怎么"),
    )
    return "knowledge" if has_technical_term and has_explanatory_intent else None


# 识别订单查询、待支付及支付异常处理意图。
def _resolve_pending_order(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    del history
    if "订单" in text and _has_any(
        text, ("待支付", "未支付", "查询", "查看", "状态", "怎么办", "支付失败")
    ):
        return "buy"
    return None


# 在课程或订单语境中识别退款、退课意图。
def _resolve_refund(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    del history
    course_or_order = _has_any(
        text, ("课程", "这门课", "那门课", "买课", "买错课", "购买", "订单")
    )
    if _has_any(text, ("退款", "退课")) and course_or_order:
        return "buy"
    return None


# 在课程或订单语境中识别购买、支付和订单预览意图。
def _resolve_purchase_action(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    del history
    course_or_order = _has_any(text, ("课程", "这门课", "那门课", "买课", "购买", "订单"))
    if _has_any(text, ("购买", "买课", "怎么买", "下单", "支付", "付款", "订单预览")) and course_or_order:
        return "buy"
    return None


# 结合业务语境或查询意图识别价格、费用与优惠相关问题。
def _resolve_pricing(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    del history
    course_or_order = _has_any(text, ("课程", "这门课", "那门课", "买课", "购买", "订单"))
    if _has_any(text, ("价格", "多少钱", "费用", "优惠", "折扣", "优惠券")) and (
        course_or_order or _has_any(text, ("查", "看", "告诉", "构成", "合理"))
    ):
        return "buy"
    return None


# 仅在课程或订单语境中将发票问题归入购买路由。
def _resolve_invoice(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    del history
    course_or_order = _has_any(text, ("课程", "这门课", "那门课", "买课", "购买", "订单"))
    if "发票" in text and course_or_order:
        return "buy"
    return None


# 识别个人课表、学习计划和学习进度查询意图。
def _resolve_personal_learning(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    del history
    personal_learning = _has_any(text, ("我的", "我目前", "我现在")) and _has_any(
        text, ("课表", "学习进度", "学习计划", "学习概览", "最近学习", "学到哪")
    )
    if personal_learning:
        return "consult"
    if "学习进度" in text and _has_any(text, ("查看", "查询", "课程", "学到哪")):
        return "consult"
    return None


# 根据课程语境及属性关键词识别课程详情咨询意图。
def _resolve_course_details(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    del history
    course_context = _has_any(text, ("课程", "这门课", "那门课"))
    course_attributes = _has_any(
        text,
        (
            "大纲",
            "课时",
            "老师",
            "讲师",
            "开课",
            "上课时间",
            "课程内容",
            "详情",
            "难度",
            "先修",
            "适合人群",
            "报名条件",
            "下架",
            "有效期",
        ),
    )
    if course_context and course_attributes:
        return "consult"
    if _has_any(text, ("多少课时", "报名条件", "课程大纲", "课程详情")):
        return "consult"
    return None


# 为未命中专属业务规则的问题提供通用路由兜底。
def _resolve_general(
    text: str, history: list[dict[str, Any]] | None
) -> AgentRoute | None:
    del text, history
    return "general"


FALLBACK_RULES = (
    ConservativeRouteRule("fallback.history.follow_up.v1", _resolve_history_follow_up),
    ConservativeRouteRule("fallback.recommend.course_request.v1", _resolve_recommend_request),
    ConservativeRouteRule("fallback.recommend.course_selection.v1", _resolve_course_selection),
    ConservativeRouteRule(
        "fallback.knowledge.high_precision.v1", _resolve_high_precision_knowledge
    ),
    ConservativeRouteRule(
        "fallback.knowledge.technical_combination.v1", _resolve_technical_explanation
    ),
    ConservativeRouteRule("fallback.buy.refund.v1", _resolve_refund),
    ConservativeRouteRule("fallback.buy.pending_order.v1", _resolve_pending_order),
    ConservativeRouteRule("fallback.buy.purchase_action.v1", _resolve_purchase_action),
    ConservativeRouteRule("fallback.buy.pricing.v1", _resolve_pricing),
    ConservativeRouteRule("fallback.buy.invoice.v1", _resolve_invoice),
    ConservativeRouteRule("fallback.consult.personal_learning.v1", _resolve_personal_learning),
    ConservativeRouteRule("fallback.consult.course_details.v1", _resolve_course_details),
    ConservativeRouteRule("fallback.general.default.v1", _resolve_general),
)


def rule_route(
    question: str, history: list[dict[str, Any]] | None = None
) -> RouteResult:
    """Use conservative combination rules after structured model routing fails."""
    active_text = _active_question_text(question)
    for rule in FALLBACK_RULES:
        route = rule.resolver(active_text, history)
        if route:
            return RouteResult(agent=route, reason=rule.rule_id)
    return RouteResult(agent="general", reason="fallback.general.default.v1")


def match_shortcut(question: str) -> ShortcutMatch | None:
    """Match one high-precision shortcut expression and expose its rule id."""
    normalized = re.sub(r"\s+", "", question.strip().lower()).rstrip("？?。！!")
    for rule in SHORTCUT_RULES:
        if any(pattern.fullmatch(normalized) for pattern in rule.patterns):
            return ShortcutMatch(rule_id=rule.rule_id, intent=rule.intent)
    return None


def shortcut_intent(question: str) -> ShortcutIntent | None:
    """识别必须绕过模型 Tool 选择的高频个人查询。"""
    match = match_shortcut(question)
    return match.intent if match else None
