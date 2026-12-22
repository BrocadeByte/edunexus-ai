import json

import pytest
from langchain_core.messages import AIMessageChunk

from app.memory.run_store import RunStore
from app.schemas.chat import ChatRequest
from app.services.chat import ChatService


class FakeStreamingGraph:
    # 保存预设图执行结果，并初始化完成状态供流式时序断言使用。
    def __init__(self, result):
        self.result = result
        self.completed = False

    # 按预设结果模拟路由更新、文本分块及最终节点更新。
    async def astream(self, state, stream_mode):
        assert stream_mode == ["messages", "updates"]
        self.state = state
        route = self.result.get("route", "general")
        yield "updates", {"route": {"route": route}}
        answer = self.result.get("answer", "")
        for content in self.result.get("chunks", [answer] if answer else []):
            yield "messages", (
                AIMessageChunk(content=content),
                {"langgraph_node": route},
            )
        update = {
            key: value
            for key, value in self.result.items()
            if key in {"answer", "params", "error"}
        }
        yield "updates", {route: update}
        self.completed = True


class FakeRepository:
    # 初始化消息写入、会话更新和运行结束的调用记录。
    def __init__(self) -> None:
        self.added_messages = []
        self.touched_sessions = []
        self.finished_runs = []

    # 模拟运行记录创建接口，本测试替身不执行持久化。
    async def start_run(self, *args) -> None:
        pass

    # 校验读取历史发生在当前问题写入之前，并返回固定的上一轮问题。
    async def recent_context(self, session_id, user_id, limit):
        assert (session_id, user_id, limit) == ("s1", 1, 2)
        assert self.added_messages == []
        return [{"role": "user", "content": "previous question"}]

    # 记录消息持久化调用参数，供测试检查已保存内容。
    async def add_message(self, *args, **kwargs) -> None:
        self.added_messages.append(args)

    # 记录会话标题及活动时间更新的调用参数。
    async def touch(self, *args) -> None:
        self.touched_sessions.append(args)

    # 记录运行结束状态及相关参数。
    async def finish_run(self, *args, **kwargs) -> None:
        self.finished_runs.append((args, kwargs))


# 消费聊天事件流并将每个 SSE 数据载荷解析为字典。
async def events(service: ChatService) -> list[dict]:
    result = []
    async for event in service.stream(ChatRequest(question="你好", sessionId="s1"), 1):
        result.append(json.loads(event["data"]))
    return result


# 验证成功回答依次输出文本分块事件和完成事件。
async def test_sse_success_contract() -> None:
    service = ChatService(
        FakeStreamingGraph(
            {"chunks": ["回", "答"], "answer": "回答"}
        ),
        RunStore(None),
    )
    result = await events(service)
    assert [event["eventType"] for event in result] == [1001, 1001, 1002]
    assert [event["eventData"] for event in result[:2]] == ["回", "答"]


# 验证图执行完成前即可向客户端输出首个文本分块。
async def test_first_token_is_emitted_before_graph_completes() -> None:
    graph = FakeStreamingGraph({"chunks": ["first", "second"], "answer": "firstsecond"})
    service = ChatService(graph, RunStore(None))
    stream = service.stream(ChatRequest(question="你好", sessionId="s1"), 1)

    first_event = json.loads((await anext(stream))["data"])

    assert first_event == {"eventData": "first", "eventType": 1001}
    assert graph.completed is False
    remaining = [json.loads(event["data"])["eventType"] async for event in stream]
    assert remaining == [1001, 1002]
    assert graph.completed is True


# 验证结构化路由模型的内部文本不会发送给客户端。
async def test_route_model_tokens_are_not_exposed_to_client() -> None:
    class GraphWithRouteTokens(FakeStreamingGraph):
        # 先模拟路由器的内部输出，再转发正常回答事件以检验过滤行为。
        async def astream(self, state, stream_mode):
            yield "messages", (
                AIMessageChunk(content='{"agent":"general"}'),
                {"langgraph_node": "route"},
            )
            async for event in super().astream(state, stream_mode):
                yield event

    service = ChatService(
        GraphWithRouteTokens({"chunks": ["answer"], "answer": "answer"}),
        RunStore(None),
    )
    result = await events(service)
    assert [event.get("eventData") for event in result if event["eventType"] == 1001] == [
        "answer"
    ]


# 验证模型错误按错误事件、完成事件的顺序输出。
async def test_sse_model_error_contract() -> None:
    service = ChatService(
        FakeStreamingGraph({"error": "模型不可用"}),
        RunStore(None),
    )
    assert [event["eventType"] for event in await events(service)] == [1004, 1002]


# 验证当前问题入库前已读取历史，且执行图收到正确的历史上下文。
async def test_stream_loads_history_before_persisting_current_question() -> None:
    graph = FakeStreamingGraph({"answer": "current answer"})
    repository = FakeRepository()
    service = ChatService(
        graph,
        RunStore(None),
        repository=repository,
        history_max_messages=2,
    )

    assert [event["eventType"] for event in await events(service)] == [1001, 1002]
    assert graph.state["history"] == [
        {"role": "user", "content": "previous question"}
    ]


# 验证首段回答后停止仍保存部分回答、更新首次会话标题并记录取消状态。
async def test_first_answer_stop_persists_partial_history_and_touches_session() -> None:
    import asyncio

    class StopAfterFirstChunkGraph:
        # 模拟输出首段回答后持续等待的执行图。
        async def astream(self, state, stream_mode):
            del state, stream_mode
            yield "updates", {"route": {"route": "general"}}
            yield "messages", (
                AIMessageChunk(content="partial answer"),
                {"langgraph_node": "general"},
            )
            await asyncio.Event().wait()

    repository = FakeRepository()
    run_store = RunStore(None)
    service = ChatService(
        StopAfterFirstChunkGraph(), run_store, repository=repository, history_max_messages=2
    )
    stream = service.stream(ChatRequest(question="首次提问", sessionId="s1"), 1)

    assert json.loads((await anext(stream))["data"])["eventData"] == "partial answer"
    assert await run_store.stop("s1") is True
    assert json.loads((await anext(stream))["data"])["eventType"] == 1002

    assistant_messages = [
        args for args in repository.added_messages if args[3] == "assistant"
    ]
    assert assistant_messages[0][4] == "partial answer"
    assert repository.touched_sessions == [("s1", "首次提问", 1)]
    assert repository.finished_runs[0][0][1] == "CANCELLED"


# 验证直接关闭事件流时仍持久化已输出的部分回答。
async def test_stream_close_persists_partial_history() -> None:
    class OneChunkGraph:
        # 仅输出一个文本分块，用于验证流关闭后的收尾持久化。
        async def astream(self, state, stream_mode):
            del state, stream_mode
            yield "messages", (
                AIMessageChunk(content="closed answer"),
                {"langgraph_node": "general"},
            )

    repository = FakeRepository()
    service = ChatService(
        OneChunkGraph(), RunStore(None), repository=repository, history_max_messages=2
    )
    stream = service.stream(ChatRequest(question="断开时保存", sessionId="s1"), 1)

    assert json.loads((await anext(stream))["data"])["eventData"] == "closed answer"
    await stream.aclose()

    assistant_messages = [
        args for args in repository.added_messages if args[3] == "assistant"
    ]
    assert assistant_messages[0][4] == "closed answer"
    assert repository.touched_sessions == [("s1", "断开时保存", 1)]
    assert repository.finished_runs[0][0][1] == "CANCELLED"


# 验证任务被取消后仍等待部分回答的持久化完成。
async def test_stream_task_cancellation_waits_for_partial_history_persistence() -> None:
    import asyncio

    class BlockingGraph:
        # 输出部分回答后阻塞，供测试从外部取消消费任务。
        async def astream(self, state, stream_mode):
            del state, stream_mode
            yield "messages", (
                AIMessageChunk(content="cancelled answer"),
                {"langgraph_node": "general"},
            )
            await asyncio.Event().wait()

    class SlowRepository(FakeRepository):
        # 初始化模拟仓储，并增加持久化完成事件。
        def __init__(self) -> None:
            super().__init__()
            self.persisted = asyncio.Event()

        # 模拟异步收尾写入，在记录运行结束后发出持久化完成信号。
        async def finish_run(self, *args, **kwargs) -> None:
            await asyncio.sleep(0)
            await super().finish_run(*args, **kwargs)
            self.persisted.set()

    repository = SlowRepository()
    service = ChatService(
        BlockingGraph(), RunStore(None), repository=repository, history_max_messages=2
    )
    stream = service.stream(ChatRequest(question="任务取消", sessionId="s1"), 1)
    assert json.loads((await anext(stream))["data"])["eventData"] == "cancelled answer"

    pending_event = asyncio.create_task(anext(stream))
    await asyncio.sleep(0)
    pending_event.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending_event

    assert repository.persisted.is_set()
    assert repository.finished_runs[0][0][1] == "CANCELLED"


# 验证工具调用指令与工具结果被过滤，只发送用户可读的最终文本。
async def test_tool_messages_and_tool_call_directives_are_not_streamed() -> None:
    from langchain_core.messages import AIMessage, ToolMessage

    class GraphWithToolMessages(FakeStreamingGraph):
        # 依次模拟购买路由、工具指令、工具结果和最终回答事件。
        async def astream(self, state, stream_mode):
            yield "updates", {"route": {"route": "buy"}}
            yield "messages", (
                AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "pre_place_order", "args": {"course_ids": [1]}, "id": "c1"}
                    ],
                ),
                {"langgraph_node": "buy"},
            )
            yield "messages", (
                ToolMessage(content='{"orderId":99}', tool_call_id="c1"),
                {"langgraph_node": "buy"},
            )
            yield "messages", (
                AIMessage(content="请确认订单预览"),
                {"langgraph_node": "buy"},
            )
            yield "updates", {"buy": {"answer": "请确认订单预览"}}

    result = await events(ChatService(GraphWithToolMessages({}), RunStore(None)))

    assert [event["eventType"] for event in result] == [1001, 1002]
    assert result[0]["eventData"] == "请确认订单预览"


# 验证课程搜索产生的 SSE 卡片参数符合已部署门户协议。
async def test_search_tool_params_match_deployed_portal_contract() -> None:
    service = ChatService(
        FakeStreamingGraph(
            {
                "route": "recommend",
                "answer": "推荐结果",
                "params": {
                    "search_courses": {
                        "data": {
                            "list": [
                                {"id": "1549025085494521857", "name": "Java 泛型"},
                                {"id": "undefined", "name": "invalid"},
                            ]
                        }
                    }
                },
            }
        ),
        RunStore(None),
    )

    result = await events(service)

    assert [event["eventType"] for event in result] == [1001, 1003, 1002]
    assert result[1]["eventData"] == {
        "courseInfo_1549025085494521857": {"id": "1549025085494521857"}
    }


# 验证非课程卡片工具只输出回答与完成事件，不额外发送门户参数。
async def test_non_course_card_tools_do_not_emit_portal_params() -> None:
    for tool_name in (
        "query_learning_progress",
        "query_my_action_items",
    ):
        service = ChatService(
            FakeStreamingGraph(
                {
                    "route": "consult" if tool_name.startswith("query") else "buy",
                    "answer": "工具结果",
                    "params": {tool_name: {"data": {"id": "1"}}},
                }
            ),
            RunStore(None),
        )

        assert [event["eventType"] for event in await events(service)] == [1001, 1002]


# 验证订单预览只输出一张旧门户卡片，并补充真实下单需用户确认的提示。
async def test_pre_place_order_emits_one_legacy_portal_card() -> None:
    service = ChatService(
        FakeStreamingGraph(
            {
                "route": "buy",
                "answer": "订单预览已生成",
                "params": {
                    "pre_place_order": {
                        "data": {
                            "orderId": 99,
                            "totalAmount": 1000,
                            "discounts": [],
                            "courses": [{"id": 7}],
                        }
                    }
                },
            }
        ),
        RunStore(None),
    )

    result = await events(service)

    assert [event["eventType"] for event in result] == [1001, 1001, 1003, 1002]
    assert "立即下单按钮后才会创建订单" in result[1]["eventData"]
    assert result[2]["eventData"] == {
        "prePlaceOrder": {
            "count": 1,
            "totalAmount": 10.0,
            "discountAmount": 0.0,
            "couponName": "",
            "payAmount": 10.0,
            "courseIds": ["7"],
            "orderId": "99",
            "couponId": None,
        }
    }


# 验证多个 Agent 连续更新时最多发送一次卡片参数事件。
async def test_multiple_agent_updates_emit_at_most_one_params_event() -> None:
    class GraphWithRepeatedParams(FakeStreamingGraph):
        # 模拟两个 Agent 先后提供不同课程参数，检验重复参数事件过滤。
        async def astream(self, state, stream_mode):
            del state, stream_mode
            yield "updates", {"route": {"route": "recommend"}}
            yield "updates", {
                "recommend": {
                    "answer": "first",
                    "params": {"query_course": {"data": {"id": 7}}},
                }
            }
            yield "updates", {
                "consult": {
                    "answer": "second",
                    "params": {"query_course": {"data": {"id": 8}}},
                }
            }

    result = await events(ChatService(GraphWithRepeatedParams({}), RunStore(None)))

    assert [event["eventType"] for event in result] == [1001, 1003, 1002]
    assert result[1]["eventData"] == {"courseInfo_7": {"id": "7"}}

# 验证等待下一条图事件时仍可响应停止请求并输出完成事件。
async def test_stop_interrupts_graph_while_waiting_for_next_event() -> None:
    import asyncio

    class BlockingGraph:
        # 创建执行启动信号，使测试可准确选择停止请求时机。
        def __init__(self) -> None:
            self.started = asyncio.Event()

        # 标记执行已启动后持续等待，模拟尚未产生下一条事件的执行图。
        async def astream(self, state, stream_mode):
            del state, stream_mode
            self.started.set()
            await asyncio.Event().wait()
            yield

    graph = BlockingGraph()
    run_store = RunStore(None)
    service = ChatService(graph, run_store)
    stream = service.stream(ChatRequest(question="你好", sessionId="s1"), 1)
    first_event = asyncio.create_task(anext(stream))

    await asyncio.wait_for(graph.started.wait(), timeout=0.5)
    assert await run_store.stop("s1") is True
    result = json.loads((await asyncio.wait_for(first_event, timeout=0.5))["data"])

    assert result["eventType"] == 1002
    await stream.aclose()


async def test_card_is_committed_before_disconnect():
    repo = FakeRepository()
    graph = FakeStreamingGraph({"route": "recommend", "answer": "推荐",
        "params": {"search_courses": {"data": {"list": [{"id": "123"}]}}}})
    service = ChatService(graph, RunStore(None), repository=repo, history_max_messages=2)
    stream = service.stream(ChatRequest(question="推荐", sessionId="s1"), 1)
    assert json.loads((await anext(stream))["data"])["eventType"] == 1001
    card = json.loads((await anext(stream))["data"])
    assert card["eventType"] == 1003
    assert repo.finished_runs[0][0][1] == "COMPLETED"
    assert repo.added_messages[-1][-1] == card["eventData"]
    await stream.aclose()
    assert len(repo.finished_runs) == 1


async def test_failed_commit_never_exposes_card():
    class FailingRepo(FakeRepository):
        async def finish_run(self, request_id, status, *args, **kwargs):
            if status == "COMPLETED":
                raise RuntimeError("commit failed")
            await super().finish_run(request_id, status, *args, **kwargs)

    repo = FailingRepo()
    graph = FakeStreamingGraph({"route": "recommend", "answer": "推荐",
        "params": {"search_courses": {"data": {"list": [{"id": "123"}]}}}})
    result = await events(ChatService(graph, RunStore(None), repository=repo, history_max_messages=2))
    assert [row["eventType"] for row in result] == [1001, 1004, 1002]
    assert repo.finished_runs[0][0][1] == "FAILED"


async def test_redis_checks_do_not_scale_with_chunks(monkeypatch):
    from unittest.mock import AsyncMock, Mock
    from app.memory import budget

    logger = Mock()
    monkeypatch.setattr(budget, "logger", logger)
    counts = []
    for size in (1, 101):
        redis = AsyncMock()
        redis.exists.return_value = 0
        redis.get.side_effect = lambda key: redis.set.await_args_list[0].args[1]
        graph = FakeStreamingGraph({"chunks": ["a"] * size, "answer": "a" * size})
        result = await events(ChatService(graph, RunStore(redis)))
        assert len(result) == size + 1
        counts.append(redis.get.await_count + redis.exists.await_count)
        fields = logger.info.call_args.kwargs
        assert fields["redis_checks"] == counts[-1]
        assert fields["status"] == "COMPLETED" and fields["chunks"] == size
        assert fields["first_text_ms"] is not None and fields["first_text_ms"] <= fields["total_ms"]
        assert set(fields["stage_ms"]) >= {"prepare", "graph", "persist"}
    assert counts == [2, 2]


@pytest.mark.parametrize("fail_routing", [True, False])
async def test_invalid_model_key_reports_auth_error_without_retry(fail_routing):
    import httpx
    from openai import AuthenticationError
    from app.core.config import Settings
    from app.graph.builder import build_graph

    class InvalidKeyModel:
        calls = 0

        def with_structured_output(self, schema):
            return self

        async def ainvoke(self, messages):
            self.calls += 1
            if not fail_routing and self.calls == 1:
                return {"agent": "general", "reason": "test"}
            response = httpx.Response(401, request=httpx.Request("POST", "https://example.invalid"))
            raise AuthenticationError("private provider response", response=response, body=None)

    model = InvalidKeyModel()
    service = ChatService(build_graph(Settings(_env_file=None), model=model), RunStore(None))
    result = await events(service)
    assert model.calls == (1 if fail_routing else 2)
    assert [e["eventType"] for e in result] == [1004, 1002]
    assert "模型服务认证失败" in result[0]["eventData"]
    assert "private provider response" not in str(result)
    model.calls = 0
    answer = await service.answer(ChatRequest(question="你好", sessionId="text-1"), 1)
    assert answer["error"] == result[0]["eventData"]
