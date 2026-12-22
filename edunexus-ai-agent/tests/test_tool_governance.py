import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.errors import ForbiddenError
from app.db.base import Base
from app.db.models import ToolCallRecord, ToolConfirmation
from app.tools.confirmation import ToolConfirmationService
from app.tools.factory import build_tool_registry
from app.tools.governance import ToolArgumentsError, ToolContext, ToolExecutor


class FakeBusinessTools:
    # 初始化业务工具替身的调用记录。
    def __init__(self) -> None:
        self.calls = []

    # 记录课程搜索关键词及服务端身份，并返回一条模拟课程。
    async def search_courses(self, keyword, page_no, page_size, user_id, request_id):
        self.calls.append(("search", keyword, user_id, request_id))
        return {"list": [{"id": 1, "name": keyword}], "total": 1}

    # 记录课程详情查询及身份参数，返回相应课程标识。
    async def query_course(self, course_id, user_id, request_id):
        self.calls.append(("course", course_id, user_id, request_id))
        return {"id": course_id}

    # 记录学习进度查询及身份参数，返回模拟结果。
    async def query_learning_progress(self, course_id, user_id, request_id):
        self.calls.append(("learning", course_id, user_id, request_id))
        return {"id": course_id}

    # 记录预览课程列表及身份参数，返回固定订单预览。
    async def pre_place_order(self, course_ids, user_id, request_id):
        self.calls.append(("preview", course_ids, user_id, request_id))
        return {"orderId": 99, "totalAmount": 1000}


class FakeTradeClient:
    # 初始化交易客户端替身的下单调用记录。
    def __init__(self) -> None:
        self.calls = []

    # 记录下单参数、身份和幂等键，并返回固定的模拟成功结果。
    async def place_order(
        self, course_ids, coupon_ids, order_id, user_id, request_id, idempotency_key
    ):
        self.calls.append(
            (course_ids, coupon_ids, order_id, user_id, request_id, idempotency_key)
        )
        return {"orderId": order_id, "payAmount": 1000, "status": 1}

    # 若成功下单流程意外发起补偿查询则触发断言失败。
    async def query_order(self, order_id, user_id, request_id):
        raise AssertionError("successful order should not require compensation lookup")


# 创建内存数据库表和会话工厂，供工具审计与确认测试使用。
async def database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


# 提取指定 Agent 可见的工具名称集合。
def tool_names(registry, agent):
    return {schema["function"]["name"] for schema in registry.schemas_for(agent)}


# 验证各 Agent 仅可见其白名单工具，且真实下单操作不会注册给模型。
def test_registry_enforces_agent_tool_whitelists() -> None:
    registry = build_tool_registry(FakeBusinessTools())
    assert tool_names(registry, "general") == set()
    assert tool_names(registry, "recommend") == {"search_courses", "query_course"}
    assert "query_learning_progress" in tool_names(registry, "consult")
    assert "pre_place_order" in tool_names(registry, "buy")
    assert {"query_pending_orders", "query_expiring_coupons"} <= tool_names(
        registry, "buy"
    )
    assert "place_order" not in tool_names(registry, "buy")


# 验证工具执行使用服务端身份，并将成功状态与风险等级写入审计。
async def test_executor_injects_identity_and_writes_audit() -> None:
    engine, sessions = await database()
    tools = FakeBusinessTools()
    executor = ToolExecutor(build_tool_registry(tools), sessions)
    context = ToolContext("request-1", "session-1", 42, "consult")

    result = await executor.execute("query_course", {"course_id": 7}, context)

    assert result == {"id": 7}
    assert tools.calls == [("course", 7, 42, "request-1")]
    async with sessions() as db:
        record = await db.scalar(select(ToolCallRecord))
        assert record.user_id == 42
        assert record.session_id == "session-1"
        assert record.risk_level == "READ_ONLY"
        assert record.status == "SUCCEEDED"
    await engine.dispose()


# 验证越过 Agent 工具白名单的调用被拒绝，且写入策略拒绝审计。
async def test_executor_rejects_tool_outside_agent_whitelist() -> None:
    engine, sessions = await database()
    executor = ToolExecutor(build_tool_registry(FakeBusinessTools()), sessions)
    with pytest.raises(PermissionError):
        await executor.execute(
            "pre_place_order",
            {"course_ids": [1]},
            ToolContext("request-2", "session-2", 42, "consult"),
        )
    async with sessions() as db:
        record = await db.scalar(select(ToolCallRecord))
        assert record.status == "POLICY_REJECTED"
    await engine.dispose()


# 验证预览工具拒绝模型提供的身份和无效课程标识，且不触发业务调用。
@pytest.mark.parametrize(
    "arguments",
    [
        {"course_ids": [1], "user_id": 999},
        {"courseIds": [1], "userId": 999},
        {"course_ids": [0]},
        {"course_ids": [-1]},
    ],
)
async def test_pre_place_order_rejects_model_supplied_identity_and_invalid_ids(
    arguments,
) -> None:
    tools = FakeBusinessTools()
    executor = ToolExecutor(build_tool_registry(tools), session_factory=None)

    with pytest.raises(ToolArgumentsError):
        await executor.execute(
            "pre_place_order",
            arguments,
            ToolContext("request-preview", "session-preview", 42, "buy"),
        )

    assert tools.calls == []


# 验证订单确认校验用户归属，重复执行仅下单一次并记录幂等重放。
async def test_confirmation_is_owner_scoped_and_idempotent() -> None:
    engine, sessions = await database()
    trade = FakeTradeClient()
    service = ToolConfirmationService(sessions, trade, 600)
    confirmation = await service.create_place_order_confirmation(
        "preview-request", "session-1", 42, [1], {"orderId": 99, "totalAmount": 1000}
    )

    with pytest.raises(ForbiddenError):
        await service.execute(
            confirmation["confirmationId"], confirmation["confirmationToken"], 43, "bad-user"
        )

    first = await service.execute(
        confirmation["confirmationId"], confirmation["confirmationToken"], 42, "execute-1"
    )
    second = await service.execute(
        confirmation["confirmationId"], confirmation["confirmationToken"], 42, "execute-2"
    )

    assert first == second == {"orderId": 99, "payAmount": 1000, "status": 1}
    assert len(trade.calls) == 1
    async with sessions() as db:
        entity = await db.get(ToolConfirmation, confirmation["confirmationId"])
        assert entity.status == "SUCCEEDED"
        records = (await db.scalars(select(ToolCallRecord).order_by(ToolCallRecord.id))).all()
        assert [record.status for record in records] == ["SUCCEEDED", "IDEMPOTENT_REPLAY"]
    await engine.dispose()


# 验证确认记录接受 Java 长整数的字符串表示，并保存为正确整数。
async def test_confirmation_accepts_java_long_serialized_as_string() -> None:
    engine, sessions = await database()
    service = ToolConfirmationService(sessions, FakeTradeClient(), 600)

    confirmation = await service.create_place_order_confirmation(
        "preview-request",
        "session-1",
        42,
        [7],
        {"orderId": "2081028978386182145", "totalAmount": 10000},
    )

    async with sessions() as db:
        entity = await db.get(ToolConfirmation, confirmation["confirmationId"])
        assert entity.arguments["orderId"] == 2081028978386182145
    await engine.dispose()


# 验证同一请求、用户和课程集合的并发预览只创建一条待确认记录。
async def test_same_request_and_course_reuses_one_pending_confirmation() -> None:
    engine, sessions = await database()
    service = ToolConfirmationService(sessions, FakeTradeClient(), 600)
    arguments = (
        "request-1",
        "session-1",
        42,
        [7],
        {"orderId": 99, "totalAmount": 1000},
    )

    first, second = await asyncio.gather(
        service.create_place_order_confirmation(*arguments),
        service.create_place_order_confirmation(*arguments),
    )

    assert first == second
    async with sessions() as db:
        entities = (await db.scalars(select(ToolConfirmation))).all()
    assert len(entities) == 1
    assert entities[0].status == "PENDING"
    await engine.dispose()


# 验证确认幂等范围包含用户、请求和课程集合，不会跨用户或课程复用。
async def test_confirmation_scope_includes_user_request_and_course_set() -> None:
    engine, sessions = await database()
    service = ToolConfirmationService(sessions, FakeTradeClient(), 600)

    values = [
        await service.create_place_order_confirmation(
            "request-1", "session-1", 42, [7], {"orderId": 99}
        ),
        await service.create_place_order_confirmation(
            "request-1", "session-2", 43, [7], {"orderId": 100}
        ),
        await service.create_place_order_confirmation(
            "request-1", "session-1", 42, [8], {"orderId": 101}
        ),
    ]

    assert len({item["confirmationId"] for item in values}) == 3
    async with sessions() as db:
        entities = (await db.scalars(select(ToolConfirmation))).all()
    assert len(entities) == 3
    await engine.dispose()


class CountingTools(FakeBusinessTools):
    def __init__(self) -> None:
        super().__init__()
        self.search_calls = 0
        self.preview_calls = 0

    async def search_courses(self, keyword, page_no, page_size, user_id, request_id):
        self.search_calls += 1
        await asyncio.sleep(0.02)
        return {"list": [{"id": 7, "name": keyword}]}

    async def pre_place_order(self, course_ids, user_id, request_id):
        self.preview_calls += 1
        return {"orderId": self.preview_calls, "totalAmount": 1000}


# 验证只读工具仍按请求复用相同调用，保留与路由无关的服务降载能力。
async def test_identical_read_tools_use_request_scoped_singleflight() -> None:
    tools = CountingTools()
    executor = ToolExecutor(build_tool_registry(tools), None)
    context = ToolContext("request-1", "session-1", 42, "recommend")

    first, second = await asyncio.gather(
        executor.execute("search_courses", {"keyword": "Java"}, context),
        executor.execute("search_courses", {"keyword": "Java"}, context),
    )

    assert first == second
    assert tools.search_calls == 1


# 验证订单预览不使用只读缓存，每次都重新执行安全检查。
async def test_preview_tools_are_never_singleflight_cached() -> None:
    tools = CountingTools()
    executor = ToolExecutor(build_tool_registry(tools), None)
    context = ToolContext("request-1", "session-1", 42, "buy")

    await executor.execute("pre_place_order", {"courseIds": [7]}, context)
    await executor.execute("pre_place_order", {"courseIds": [7]}, context)

    assert tools.preview_calls == 2


# 验证业务客户端始终转发当前用户及请求追踪标识。
async def test_service_client_always_forwards_user_identity() -> None:
    import httpx
    import respx

    from app.clients.course import CourseClient

    with respx.mock(base_url="http://course-service") as router:
        route = router.get("/course/7").mock(
            return_value=httpx.Response(200, json={"code": 200, "data": {"id": 7}})
        )
        client = CourseClient("http://course-service", 1)
        try:
            result = await client.full_info(7, 42, "request-id")
        finally:
            await client.close()

    assert result == {"id": 7}
    assert route.calls[0].request.headers["user-info"] == "42"
    assert route.calls[0].request.headers["x-request-id"] == "request-id"
# 验证执行图绑定工具后使用服务端上下文执行，并保留工具产物。
async def test_langgraph_executes_bound_tool_with_server_context() -> None:
    from langchain_core.messages import AIMessage

    from app.core.config import Settings
    from app.graph.builder import build_graph

    class ToolCallingModel:
        # 初始化工具调用模型的轮次和已绑定工具结构。
        def __init__(self):
            self.calls = 0
            self.schemas = []

        # 记录传入的工具结构并返回当前模型替身。
        def bind_tools(self, schemas):
            self.schemas = schemas
            return self

        # 先请求课程详情工具，再核对返回数据并输出最终回答。
        async def ainvoke(self, messages):
            self.calls += 1
            if self.calls == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "query_course",
                            "args": {"course_id": 7},
                            "id": "tool-call-1",
                            "type": "tool_call",
                        }
                    ],
                )
            assert messages[-1].content == '{"id": 7}'
            return AIMessage(content="课程查询完成")

    engine, sessions = await database()
    tools = FakeBusinessTools()
    model = ToolCallingModel()
    executor = ToolExecutor(build_tool_registry(tools), sessions)
    graph = build_graph(
        Settings(_env_file=None), model=model, tool_executor=executor
    )

    result = await graph.ainvoke(
        {
            "request_id": "graph-request",
            "session_id": "graph-session",
            "user_id": 42,
            "question": "课程 7 的详情是什么",
        }
    )

    assert result["answer"] == "课程查询完成"
    assert result["params"] == {"query_course": {"data": {"id": 7}}}
    assert tools.calls == [("course", 7, 42, "graph-request")]
    assert "query_course" in {
        schema["function"]["name"] for schema in model.schemas
    }
    await engine.dispose()

# 验证工具执行器兼容驼峰形式的课程标识参数。
async def test_executor_accepts_camel_case_course_id() -> None:
    engine, sessions = await database()
    tools = FakeBusinessTools()
    executor = ToolExecutor(build_tool_registry(tools), sessions)

    result = await executor.execute(
        "query_learning_progress",
        {"courseId": 1468},
        ToolContext("request-camel", "session-camel", 42, "consult"),
    )

    assert result == {"id": 1468}
    assert tools.calls == [("learning", 1468, 42, "request-camel")]
    await engine.dispose()


# 验证下游业务错误文案能够被保留并传递给调用方。
async def test_service_client_preserves_downstream_business_error() -> None:
    import httpx
    import respx

    from app.clients.learning import LearningClient
    from app.core.errors import BusinessServiceError

    with respx.mock(base_url="http://learning-service") as router:
        router.get("/learning-records/course/1468").mock(
            return_value=httpx.Response(
                400, text="您尚未报名该课程，暂无学习进度"
            )
        )
        client = LearningClient("http://learning-service", 1)
        try:
            with pytest.raises(BusinessServiceError) as exc_info:
                await client.course_progress(1468, 42, "request-id")
        finally:
            await client.close()

    assert exc_info.value.message == "您尚未报名该课程，暂无学习进度"


async def test_tool_metrics_count_success_and_failure_without_arguments():
    from app.memory.budget import RequestUsage, request_usage

    usage = RequestUsage("metrics")
    token = request_usage.set(usage)
    try:
        executor = ToolExecutor(build_tool_registry(FakeBusinessTools()), None)
        context = ToolContext("metrics", "session", 42, "consult")
        await executor.execute("query_course", {"course_id": 7}, context)
        with pytest.raises(ToolArgumentsError):
            await executor.execute("query_course", {"course_id": "private-input"}, context)
        fields = usage.metrics.fields()
        assert fields["stage_calls"]["tool.query_course"] == 2
        assert fields["stage_failures"]["tool.query_course"] == 1
        assert "private-input" not in str(fields)
    finally:
        request_usage.reset(token)
