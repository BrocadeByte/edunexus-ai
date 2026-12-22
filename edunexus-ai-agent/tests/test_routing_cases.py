from dataclasses import dataclass
from types import SimpleNamespace

import pytest

import app.graph.builder as builder_module
from app.core.config import Settings
from app.graph.builder import (
    FALLBACK_RULES,
    SHORTCUT_RULES,
    build_graph,
    rule_route,
    shortcut_intent,
)
from app.schemas.chat import RouteResult


@dataclass(frozen=True)
class RoutingCase:
    question: str
    expected: str
    category: str
    history: tuple[tuple[str, str], ...] = ()

    # 将用例中的历史二元组转换为路由器接收的角色与内容字典。
    def recent_history(self) -> list[dict[str, str]]:
        return [
            {"role": role, "content": content}
            for role, content in self.history
        ]


# 验证路由结果兼容模型提供方使用的不同 Agent 字段别名。
@pytest.mark.parametrize("field_name", ["agent", "selectedAgent", "selected_agent"])
def test_route_result_accepts_provider_selected_agent_alias(field_name) -> None:
    result = RouteResult.model_validate(
        {field_name: "buy", "reason": "用户要求生成订单预览"}
    )

    assert result.agent == "buy"
    assert result.model_dump() == {
        "agent": "buy",
        "reason": "用户要求生成订单预览",
    }


# This corpus is intentionally kept in source control instead of generated at
# test time. New production misroutes should be added here before rules change.
ROUTING_CASES = (
    # Normal business questions
    RoutingCase("推荐一门 Java 课程", "recommend", "normal_business"),
    RoutingCase("零基础适合什么课程？", "recommend", "normal_business"),
    RoutingCase("我接下来该学什么？", "recommend", "normal_business"),
    RoutingCase("帮我选课", "recommend", "normal_business"),
    RoutingCase("Java 课程和 Python 课程哪个更适合我？", "recommend", "normal_business"),
    RoutingCase("课程大纲是什么？", "consult", "normal_business"),
    RoutingCase("这门课的讲师是谁？", "consult", "normal_business"),
    RoutingCase("一共有多少课时？", "consult", "normal_business"),
    RoutingCase("这门课程难度大吗？", "consult", "normal_business"),
    RoutingCase("查看 Java 课程学习进度", "consult", "normal_business"),
    RoutingCase("怎么买课程？", "buy", "normal_business"),
    RoutingCase("这门课价格是多少？", "buy", "normal_business"),
    RoutingCase("现在有什么课程折扣？", "buy", "normal_business"),
    RoutingCase("买错课怎么退款？", "buy", "normal_business"),
    RoutingCase("帮我查看订单状态", "buy", "normal_business"),
    RoutingCase("购买课程后怎么开发票？", "buy", "normal_business"),
    RoutingCase("课程付款失败怎么办？", "buy", "normal_business"),
    RoutingCase("这门课程什么时候开课？", "consult", "normal_business"),
    RoutingCase("介绍一下课程详情", "consult", "normal_business"),
    RoutingCase("报名条件有哪些？", "consult", "normal_business"),
    # Technical questions, including business-domain words that must not win.
    RoutingCase("什么是订单幂等性？", "knowledge", "technical"),
    RoutingCase("课程系统怎么实现权限控制？", "knowledge", "technical"),
    RoutingCase("价格字段为什么应该使用 BigDecimal？", "knowledge", "technical"),
    RoutingCase("订单表的索引应该如何设计？", "knowledge", "technical"),
    RoutingCase("课程接口为什么要分页？", "knowledge", "technical"),
    RoutingCase("解释一下订单事务的原理", "knowledge", "technical"),
    RoutingCase("课程缓存一致性怎么实现？", "knowledge", "technical"),
    RoutingCase("订单消息如何保证最终一致性？", "knowledge", "technical"),
    RoutingCase("课程价格计算如何保证精度？", "knowledge", "technical"),
    RoutingCase("课程权限里 JWT 和 OAuth 有什么区别？", "knowledge", "technical"),
    RoutingCase("订单服务为什么要用 Redis 分布式锁？", "knowledge", "technical"),
    RoutingCase("课程搜索算法的原理是什么？", "knowledge", "technical"),
    RoutingCase("价格缓存失效为什么会引起数据不一致？", "knowledge", "technical"),
    RoutingCase("订单支付回调的幂等机制怎么设计？", "knowledge", "technical"),
    RoutingCase("课程数据的数据库表如何设计？", "knowledge", "technical"),
    # Conflicting keywords
    RoutingCase("推荐一门价格合适的 Java 课程", "recommend", "conflict"),
    RoutingCase("Java 课程和 Python 课程有什么区别？", "recommend", "conflict"),
    RoutingCase("订单退款的操作流程是什么？", "buy", "conflict"),
    RoutingCase("看看课程内容和价格", "buy", "conflict"),
    RoutingCase("推荐一个讲师好而且价格合理的课程", "recommend", "conflict"),
    RoutingCase("解释一下课程价格构成", "buy", "conflict"),
    RoutingCase("订单状态之间有什么区别？", "buy", "conflict"),
    RoutingCase("课程系统和订单系统的接口怎么设计？", "knowledge", "conflict"),
    # Negation
    RoutingCase("不要看订单，解释 Redis 原理", "knowledge", "negation"),
    RoutingCase("不用推荐课程，我想查价格", "buy", "negation"),
    RoutingCase("不想买课，只想了解课程大纲", "consult", "negation"),
    RoutingCase("别解释原理，直接告诉我怎么买课", "buy", "negation"),
    RoutingCase("不需要查看价格，推荐 Java 课程", "recommend", "negation"),
    RoutingCase("不是要推荐课程，只想了解并发原理", "knowledge", "negation"),
    # Follow-ups must use recent history.
    RoutingCase(
        "上一门课里哪个好？",
        "recommend",
        "follow_up",
        (("user", "推荐几门 Java 课程"), ("assistant", "这里有三门候选课程。")),
    ),
    RoutingCase(
        "继续说说",
        "knowledge",
        "follow_up",
        (("user", "解释 Redis 持久化原理"), ("assistant", "Redis 有两类持久化方式。")),
    ),
    RoutingCase(
        "那门课的老师呢？",
        "consult",
        "follow_up",
        (("user", "介绍一下这门课程的大纲"), ("assistant", "课程分为四个模块。")),
    ),
    RoutingCase(
        "上面这些哪个更值得学？",
        "recommend",
        "follow_up",
        (("user", "推荐几门 Python 课程"), ("assistant", "可以考虑以下课程。")),
    ),
    RoutingCase(
        "刚才那个订单怎么办？",
        "buy",
        "follow_up",
        (("user", "我的订单支付失败了"), ("assistant", "可以先核对订单状态。")),
    ),
    # General conversation
    RoutingCase("你好", "general", "general"),
    RoutingCase("谢谢你的帮助", "general", "general"),
    RoutingCase("你是谁？", "general", "general"),
    RoutingCase("讲个笑话", "general", "general"),
    RoutingCase("今天天气怎么样？", "general", "general"),
)


COMPOSITE_ROUTING_CASES = (
    RoutingCase("推荐一门 Java 课程并告诉我价格", "recommend", "composite"),
    RoutingCase("先介绍课程大纲，再告诉我怎么购买", "buy", "composite"),
    RoutingCase("解释 Redis 原理，再推荐一门配套课程", "recommend", "composite"),
    RoutingCase("查一下课程价格并生成订单预览", "buy", "composite"),
    RoutingCase("看看课程大纲和我的学习进度", "consult", "composite"),
    RoutingCase("说明订单退款流程和幂等设计", "knowledge", "composite"),
)


SHORTCUT_CASES = (
    ("今天我该做什么？", "action_items"),
    ("帮我看看今日待办", "action_items"),
    ("我的待办有哪些？", "action_items"),
    ("我最近在学什么？", "learning_overview"),
    ("最近在学什么课程？", "learning_overview"),
    ("我想知道最近学什么", "learning_overview"),
    ("哪些课程快过期？", "expiring_courses"),
    ("查一下即将过期的课程", "expiring_courses"),
    ("有没有课快过期？", "expiring_courses"),
    ("我有哪些待支付订单？", "pending_orders"),
    ("帮我查待支付订单", "pending_orders"),
    ("查看未支付订单", "pending_orders"),
    ("哪些优惠券快过期？", "expiring_coupons"),
    ("查一下即将过期的优惠券", "expiring_coupons"),
    ("我有临期优惠券吗？", "expiring_coupons"),
)


# 验证固定路由语料数量达标，且覆盖业务、技术、冲突、否定、追问和通用场景。
def test_fixed_routing_corpus_has_required_size_and_coverage() -> None:
    assert len(ROUTING_CASES) >= 50
    assert {case.category for case in ROUTING_CASES} == {
        "normal_business",
        "technical",
        "conflict",
        "negation",
        "follow_up",
        "general",
    }


# 验证复合请求遵循主目标优先策略，每次只产生一个路由结果。
@pytest.mark.parametrize("case", COMPOSITE_ROUTING_CASES)
def test_composite_requests_select_one_route(case: RoutingCase) -> None:
    result = rule_route(case.question)
    assert result.agent == case.expected


# 验证复合请求在执行图中只运行一次所选 Agent，不会拆分成多个任务。
@pytest.mark.parametrize("case", COMPOSITE_ROUTING_CASES)
async def test_composite_requests_execute_one_agent(case: RoutingCase) -> None:
    class AgentOnlyModel:
        def __init__(self):
            self.calls = 0

        async def ainvoke(self, messages):
            self.calls += 1
            assert isinstance(messages, list)
            return SimpleNamespace(content="单路由回答")

    model = AgentOnlyModel()
    result = await build_graph(Settings(_env_file=None), model=model).ainvoke(
        {
            "request_id": "single-route-composite",
            "session_id": "single-route-session",
            "user_id": 42,
            "question": case.question,
        }
    )

    assert result["route"] == case.expected
    assert model.calls == 1


# 在固定语料上统计规则路由准确率，并要求不低于百分之九十五。
def test_fixed_routing_corpus_accuracy_is_at_least_95_percent() -> None:
    mismatches = []
    for case in ROUTING_CASES:
        actual = rule_route(case.question, case.recent_history()).agent
        if actual != case.expected:
            mismatches.append(f"{case.question!r}: expected={case.expected}, actual={actual}")

    accuracy = (len(ROUTING_CASES) - len(mismatches)) / len(ROUTING_CASES)
    assert accuracy >= 0.95, f"accuracy={accuracy:.2%}; " + "; ".join(mismatches)


# 验证快捷规则和兜底规则都有唯一且带版本后缀的稳定标识。
def test_every_routing_rule_has_a_unique_stable_rule_id() -> None:
    rule_ids = [rule.rule_id for rule in (*SHORTCUT_RULES, *FALLBACK_RULES)]

    assert len(rule_ids) == len(set(rule_ids))
    assert all(rule_id.startswith(("shortcut.", "fallback.")) for rule_id in rule_ids)
    assert all(rule_id.endswith(".v1") for rule_id in rule_ids)


# 验证课程、价格等单个宽泛词不会直接触发专属业务路由。
@pytest.mark.parametrize("question", ["课程", "价格", "订单", "区别"])
def test_single_broad_keywords_cannot_select_a_business_agent(question: str) -> None:
    result = rule_route(question)

    assert result.agent == "general"
    assert result.reason == "fallback.general.default.v1"


# 验证保守关键词组合既命中正确 Agent，也返回对应规则标识。
@pytest.mark.parametrize(
    ("question", "agent", "rule_id"),
    [
        ("查询待支付订单", "buy", "fallback.buy.pending_order.v1"),
        ("订单退款怎么办", "buy", "fallback.buy.refund.v1"),
        ("推荐一门 Java 课程", "recommend", "fallback.recommend.course_request.v1"),
        ("查看我的学习进度", "consult", "fallback.consult.personal_learning.v1"),
        ("解释订单幂等原理", "knowledge", "fallback.knowledge.high_precision.v1"),
    ],
)
def test_conservative_combinations_expose_their_rule_id(
    question: str, agent: str, rule_id: str
) -> None:
    result = rule_route(question)

    assert result.agent == agent
    assert result.reason == rule_id


# 验证包含业务快捷词的技术实现问题不会误触发快捷查询。
@pytest.mark.parametrize(
    "question",
    [
        "什么是待支付订单状态机？",
        "怎么实现课程快过期提醒？",
        "解释优惠券快过期的判断算法",
        "分析最近在学什么推荐算法",
        "今日待办接口怎么实现？",
    ],
)
def test_shortcuts_reject_technical_sentences_containing_shortcut_words(
    question: str,
) -> None:
    assert shortcut_intent(question) is None


# 验证五类快捷意图的固定测试语料全部命中预期类别。
@pytest.mark.parametrize(("question", "expected"), SHORTCUT_CASES)
def test_five_shortcut_intents_have_100_percent_hit_rate(
    question: str, expected: str
) -> None:
    assert shortcut_intent(question) == expected


# 验证带业务词的技术问题仍路由到知识 Agent。
@pytest.mark.parametrize(
    "case", [case for case in ROUTING_CASES if case.category == "technical"]
)
def test_business_words_never_send_technical_questions_to_business_agents(
    case: RoutingCase,
) -> None:
    assert rule_route(case.question).agent == "knowledge"


# 通过已确认的线上误路由样例验证历史问题不再回归。
@pytest.mark.parametrize(
    ("question", "expected", "history"),
    [
        ("什么是订单幂等性？", "knowledge", []),
        ("课程系统怎么实现权限控制？", "knowledge", []),
        ("推荐一门价格合适的 Java 课程", "recommend", []),
        ("不要看订单，解释 Redis 原理", "knowledge", []),
        (
            "上一门课里哪个好？",
            "recommend",
            [{"role": "user", "content": "推荐几门 Java 课程"}],
        ),
    ],
)
def test_confirmed_production_misroutes_stay_fixed(
    question: str, expected: str, history: list[dict[str, str]]
) -> None:
    assert rule_route(question, history).agent == expected


# 验证执行图能根据历史上下文将追问交回推荐 Agent。
async def test_graph_route_node_uses_history_for_follow_up() -> None:
    class AgentOnlyModel:
        # 校验追问直接进入 Agent 消息调用，并返回课程选择建议。
        async def ainvoke(self, messages):
            assert not isinstance(messages, str), "follow-up unexpectedly reached model router"
            return SimpleNamespace(content="更推荐第一门课程。")

    result = await build_graph(
        Settings(_env_file=None), model=AgentOnlyModel()
    ).ainvoke(
        {
            "request_id": "routing-history-request",
            "session_id": "routing-history-session",
            "user_id": 42,
            "question": "上一门课里哪个好？",
            "history": [
                {"role": "user", "content": "推荐几门 Java 课程"},
                {"role": "assistant", "content": "这里有三门候选课程。"},
            ],
        }
    )

    assert result["route"] == "recommend"
    assert result["route_reason"] == "fallback.history.follow_up.v1"


# 验证可用的结构化模型路由优先于保守规则兜底。
async def test_structured_model_route_runs_before_conservative_fallback() -> None:
    class StructuredRouter:
        calls = 0

        # 记录路由调用并校验规则说明，返回优先于兜底规则的知识路由。
        async def ainvoke(self, prompt):
            self.calls += 1
            assert "单个词不能独立决定类别" in prompt
            return RouteResult(agent="knowledge", reason="model-overrides-fallback")

    class Model:
        # 初始化可记录调用次数的结构化路由器。
        def __init__(self):
            self.router = StructuredRouter()

        # 校验路由结果结构并返回已配置的路由器替身。
        def with_structured_output(self, schema):
            assert schema["title"] == "RouteResult"
            assert "agent" in schema["properties"]
            return self.router

        # 校验 Agent 收到消息列表，并返回结构化路由后的模拟回答。
        async def ainvoke(self, messages):
            assert isinstance(messages, list)
            return SimpleNamespace(content="结构化模型选择了知识 Agent。")

    model = Model()
    result = await build_graph(Settings(_env_file=None), model=model).ainvoke(
        {
            "request_id": "model-first-request",
            "session_id": "model-first-session",
            "user_id": 42,
            "question": "推荐一门 Java 课程",
        }
    )

    assert model.router.calls == 1
    assert result["route"] == "knowledge"
    assert result["route_reason"] == "model.structured:model-overrides-fallback"


# 验证结构化路由失败时采用规则兜底，并记录稳定的命中规则标识。
async def test_model_route_failure_uses_rule_id_fallback() -> None:
    class FailingRouter:
        # 模拟结构化路由器不可用的异常。
        async def ainvoke(self, prompt):
            raise RuntimeError("router unavailable")

    class Model:
        # 返回会在调用时失败的结构化路由器替身。
        def with_structured_output(self, schema):
            return FailingRouter()

        # 为兜底后的购买 Agent 返回订单状态提示。
        async def ainvoke(self, messages):
            return SimpleNamespace(content="请先查看订单状态。")

    result = await build_graph(Settings(_env_file=None), model=Model()).ainvoke(
        {
            "request_id": "fallback-request",
            "session_id": "fallback-session",
            "user_id": 42,
            "question": "查询订单状态",
        }
    )

    assert result["route"] == "buy"
    assert result["route_reason"] == "fallback.buy.pending_order.v1"


# 验证模型不支持结构化路由时仍能使用保守业务规则。
async def test_missing_structured_router_uses_conservative_fallback() -> None:
    class AgentOnlyModel:
        # 校验规则路由后的 Agent 输入格式，并返回学习进度回答。
        async def ainvoke(self, messages):
            assert isinstance(messages, list)
            return SimpleNamespace(content="这是你的学习进度。")

    result = await build_graph(
        Settings(_env_file=None), model=AgentOnlyModel()
    ).ainvoke(
        {
            "request_id": "missing-router-request",
            "session_id": "missing-router-session",
            "user_id": 42,
            "question": "查看我的学习进度",
        }
    )

    assert result["route"] == "consult"
    assert result["route_reason"] == "fallback.consult.personal_learning.v1"


# 验证快捷意图只匹配一次，且意图和规则标识都存入执行图状态。
async def test_shortcut_is_matched_once_and_stored_in_graph_state(monkeypatch) -> None:
    class RouterMustNotRun:
        # 若快捷请求误进入结构化路由器则触发断言失败。
        async def ainvoke(self, prompt):
            raise AssertionError("shortcut unexpectedly reached structured router")

    class ModelMustNotRun:
        # 提供禁止调用的结构化路由器，检验快捷分支是否绕过模型。
        def with_structured_output(self, schema):
            return RouterMustNotRun()

        # 若快捷请求误进入 Agent 模型则触发断言失败。
        async def ainvoke(self, messages):
            raise AssertionError("shortcut unexpectedly reached Agent model")

    calls = 0
    original = builder_module.match_shortcut

    # 统计快捷匹配调用次数，并转发给原始匹配函数。
    def counted_match(question: str):
        nonlocal calls
        calls += 1
        return original(question)

    monkeypatch.setattr(builder_module, "match_shortcut", counted_match)
    result = await build_graph(Settings(_env_file=None), model=ModelMustNotRun()).ainvoke(
        {
            "request_id": "shortcut-once-request",
            "session_id": "shortcut-once-session",
            "user_id": 42,
            "question": "今天我该做什么？",
        }
    )

    assert calls == 1
    assert result["route"] == "consult"
    assert result["route_reason"] == "shortcut.action_items.v1"
    assert result["shortcut_intent"] == "action_items"
