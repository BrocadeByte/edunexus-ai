import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
from langchain_core.messages import AIMessageChunk

from app.core.config import Settings
from app.core.nacos_config import get_nacos_settings
from app.db.base import Base
from app.db.session import Database
from app.memory.run_store import RunStore
from app.schemas.chat import ChatRequest


class FakeGraph:
    # 校验纯文本调用传入的用户及会话标识，并返回固定回答。
    async def ainvoke(self, state):
        assert state["user_id"] == 7
        assert state["session_id"] == "text-7"
        return {"answer": "plain text answer"}

    # 模拟中文文本分块与最终状态，供 Java 兼容接口测试使用。
    async def astream(self, state, stream_mode):
        del state, stream_mode
        from langchain_core.messages import AIMessageChunk

        yield "updates", {"route": {"route": "general"}}
        yield "messages", (
            AIMessageChunk(content="兼容测试成功"),
            {"langgraph_node": "general"},
        )
        yield "updates", {
            "general": {
                "answer": "兼容测试成功",
            }
        }


async def create_schema(database: Database) -> None:
    """验证当前测试场景的输入、输出和兼容性行为。"""
    async with database.engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


def gateway_headers() -> dict[str, str]:
    """验证当前测试场景的输入、输出和兼容性行为。"""
    return {"user-info": "7", "x-request-from": "gateway", "requestId": "gateway-test-id"}


async def test_chat_response_close_persists_first_partial_answer_and_title(
    monkeypatch,
) -> None:
    """Closing the outer SSE stream must close and persist the inner chat stream."""
    import asyncio
    import importlib

    chat_api = importlib.import_module("app.api.chat")
    records = SimpleNamespace(messages=[], touched=[], finished=[])

    class FakeRepository:
        # 保存流式请求所使用的模拟数据库会话。
        def __init__(self, db) -> None:
            self.db = db

        # 校验接口传入的会话标识与用户归属。
        async def require_owned(self, session_id, user_id) -> None:
            assert (session_id, user_id) == ("first-session", 7)

        # 模拟运行创建接口，不写入实际数据库。
        async def start_run(self, *args) -> None:
            pass

        # 模拟首次会话没有历史消息。
        async def recent_context(self, *args):
            return []

        # 确认数据库尚未关闭，再记录待保存消息。
        async def add_message(self, *args, **kwargs) -> None:
            assert not self.db.closed
            records.messages.append(args)

        # 确认数据库尚未关闭，再记录会话标题更新。
        async def touch(self, *args) -> None:
            assert not self.db.closed
            records.touched.append(args)

        # 确认数据库尚未关闭，再记录运行结束状态。
        async def finish_run(self, *args, **kwargs) -> None:
            assert not self.db.closed
            records.finished.append(args)

    class BlockingGraph:
        # 输出部分回答后阻塞，模拟连接关闭前尚未完成的聊天。
        async def astream(self, state, stream_mode):
            del state, stream_mode
            yield "messages", (
                AIMessageChunk(content="partial answer"),
                {"langgraph_node": "general"},
            )
            await asyncio.Event().wait()

    class StreamDb:
        closed = False

        async def rollback(self):
            assert not self.closed

    stream_db = StreamDb()

    class SessionContext:
        # 进入异步上下文时提供模拟流式数据库会话。
        async def __aenter__(self):
            return stream_db

        # 退出异步上下文时标记数据库会话已关闭。
        async def __aexit__(self, *args):
            stream_db.closed = True

    database = SimpleNamespace(session_factory=lambda: SessionContext())
    app = SimpleNamespace(
        state=SimpleNamespace(
            database=database,
            graph=BlockingGraph(),
            run_store=RunStore(None),
        )
    )
    request = SimpleNamespace(app=app)
    monkeypatch.setattr(chat_api, "SessionRepository", FakeRepository)
    monkeypatch.setattr(
        chat_api,
        "get_settings",
        lambda: Settings(_env_file=None, redis_url=None),
    )

    response = await chat_api.chat(
        ChatRequest(question="first question", sessionId="first-session"),
        request,
        object(),
        7,
    )
    first_event = await anext(response.body_iterator)
    assert json.loads(first_event["data"])["eventData"] == "partial answer"

    stop_task = asyncio.create_task(
        chat_api.stop("first-session", request, object(), 7)
    )
    await asyncio.sleep(0)
    assert stop_task.done() is False

    final_event = await anext(response.body_iterator)
    assert json.loads(final_event["data"])["eventType"] == 1002
    await stop_task

    await response.body_iterator.aclose()

    assistant_messages = [args for args in records.messages if args[3] == "assistant"]
    assert assistant_messages[0][4] == "partial answer"
    assert records.touched == [("first-session", "first question", 7)]
    assert records.finished[0][1] == "CANCELLED"
    assert stream_db.closed is True


def test_gateway_create_session_then_stream_chat(monkeypatch, tmp_path) -> None:
    """验证当前测试场景的输入、输出和兼容性行为。"""
    monkeypatch.setenv("LONG_TERM_MEMORY_ENABLED", "false")
    monkeypatch.setenv("NACOS_ENABLED", "false")
    monkeypatch.setenv("REDIS_URL", "")
    get_nacos_settings.cache_clear()
    from app.main import app

    with TestClient(app) as client:
        database = Database(Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 'contract.db'}"))
        client.portal.call(create_schema, database)
        app.state.database = database
        app.state.graph = FakeGraph()
        app.state.run_store = RunStore(None)

        session_response = client.post("/session?n=3", headers=gateway_headers())
        assert session_response.status_code == 200
        session_body = session_response.json()
        assert session_body["code"] == 200
        assert session_body["msg"] == "OK"
        assert session_body["requestId"] == "gateway-test-id"
        session_id = session_body["data"]["sessionId"]

        chat_response = client.post(
            "/chat",
            headers=gateway_headers(),
            json={"question": "你好", "sessionId": session_id},
        )
        assert chat_response.status_code == 200
        assert chat_response.headers["content-type"].startswith("text/event-stream")
        events = [
            json.loads(line.removeprefix("data: "))
            for line in chat_response.text.splitlines()
            if line.startswith("data: ")
        ]
        assert [event["eventType"] for event in events] == [1001, 1002]
        assert events[0]["eventData"] == "兼容测试成功"

        history_response = client.get(
            f"/session/{session_id}", headers=gateway_headers()
        )
        assert history_response.status_code == 200
        assert history_response.json()["data"] == [
            {"type": "USER", "content": "你好", "params": None},
            {"type": "ASSISTANT", "content": "兼容测试成功", "params": {}},
        ]
        url = f"/session/{session_id}/messages"
        page = client.get(url + "?limit=1", headers=gateway_headers()).json()["data"]
        assert page == {"items": history_response.json()["data"][1:], "nextBefore": 2}
        older = client.get(url + "?limit=1&before=2", headers=gateway_headers()).json()["data"]
        assert older == {"items": history_response.json()["data"][:1], "nextBefore": None}
        for invalid in ("limit=101", "limit=0", "before=0"):
            assert client.get(url + "?" + invalid, headers=gateway_headers()).json()["code"] == 400
        client.portal.call(database.dispose)


def test_gateway_validation_error_uses_java_contract(monkeypatch) -> None:
    """验证当前测试场景的输入、输出和兼容性行为。"""
    monkeypatch.setenv("LONG_TERM_MEMORY_ENABLED", "false")
    monkeypatch.setenv("NACOS_ENABLED", "false")
    monkeypatch.setenv("REDIS_URL", "")
    get_nacos_settings.cache_clear()
    from app.main import app

    with TestClient(app) as client:
        response = client.post("/chat", headers=gateway_headers(), json={"question": "你好"})

    assert response.status_code == 200
    assert response.json()["code"] == 400
    assert response.json()["data"] is None
    assert response.json()["requestId"] == "gateway-test-id"

# 验证 Feign 文本聊天接口返回纯文本内容及正确的响应类型。
def test_feign_chat_text_returns_plain_text(monkeypatch) -> None:
    monkeypatch.setenv("LONG_TERM_MEMORY_ENABLED", "false")
    monkeypatch.setenv("NACOS_ENABLED", "false")
    monkeypatch.setenv("REDIS_URL", "")
    get_nacos_settings.cache_clear()
    from app.main import app

    with TestClient(app) as client:
        app.state.graph = FakeGraph()
        response = client.post(
            "/chat/text",
            headers={"Content-Type": "text/plain", "user-info": "7", "x-request-from": "feign"},
            content="answer this question",
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert response.text == "plain text answer"


def test_gateway_origin_chat_text_preserves_plain_text(monkeypatch) -> None:
    """Feign 链路继承 gateway 来源头时，纯文本端点仍不能被 JSON 包装。"""
    monkeypatch.setenv("LONG_TERM_MEMORY_ENABLED", "false")
    monkeypatch.setenv("NACOS_ENABLED", "false")
    monkeypatch.setenv("REDIS_URL", "")
    get_nacos_settings.cache_clear()
    from app.main import app

    class ChineseTextGraph(FakeGraph):
        # 校验用户身份并返回中文纯文本，检查网关来源请求的响应编码和格式。
        async def ainvoke(self, state):
            assert state["user_id"] == 7
            return {"answer": "这是一段纯文本回答，不是 JSON。"}

    with TestClient(app) as client:
        app.state.graph = ChineseTextGraph()
        response = client.post(
            "/chat/text",
            headers={
                "Content-Type": "text/plain",
                "user-info": "7",
                "x-request-from": "gateway",
                "requestId": "feign-from-gateway",
            },
            content="请回答这个问题",
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["requestId"] == "feign-from-gateway"
    assert response.text == "这是一段纯文本回答，不是 JSON。"
