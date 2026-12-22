import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.errors import NotFoundError
from app.db.base import Base
from app.db.models import ChatMessage, ChatSession
from app.repositories.session import SessionRepository


async def test_session_operations_are_scoped_to_owner() -> None:
    """验证当前测试场景的输入、输出和兼容性行为。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        db.add(ChatSession(id=1, session_id="owned", user_id=10, creater=10, updater=10))
        await db.commit()
        repository = SessionRepository(db)
        assert (await repository.require_owned("owned", 10)).user_id == 10
        with pytest.raises(NotFoundError):
            await repository.require_owned("owned", 11)
        with pytest.raises(NotFoundError):
            await repository.message_page("owned", 11, None, 10)
        with pytest.raises(NotFoundError):
            await repository.rename("owned", "越权修改", 11)
    await engine.dispose()

# 验证近期上下文按条数截取后仍以时间正序返回。
async def test_recent_context_returns_limited_messages_in_chronological_order() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        db.add(ChatSession(id=1, session_id="owned", user_id=10, creater=10, updater=10))
        db.add_all(
            [
                ChatMessage(
                    session_id="owned",
                    request_id=f"request-{sequence}",
                    role=role,
                    content=content,
                    sequence=sequence,
                )
                for sequence, role, content in (
                    (1, "user", "first question"),
                    (2, "assistant", "first answer"),
                    (3, "tool", "internal tool output"),
                    (4, "user", "latest question"),
                    (5, "assistant", "latest answer"),
                )
            ]
        )
        await db.commit()

        context = await SessionRepository(db).recent_context("owned", 10, 3)

        assert context == [
            {"role": "assistant", "content": "first answer"},
            {"role": "user", "content": "latest question"},
            {"role": "assistant", "content": "latest answer"},
        ]
    await engine.dispose()

# 验证历史消息过滤内部参数和不属于公开卡片协议的参数。
async def test_messages_hide_internal_params_but_keep_business_params() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        db.add(ChatSession(id=1, session_id="owned", user_id=10, creater=10, updater=10))
        db.add_all(
            [
                ChatMessage(
                    session_id="owned",
                    request_id="request-1",
                    role="assistant",
                    content="plain answer",
                    params={"agent": "general"},
                    sequence=1,
                ),
                ChatMessage(
                    session_id="owned",
                    request_id="request-2",
                    role="assistant",
                    content="course answer",
                    params={"agent": "recommend", "courseId": 101},
                    sequence=2,
                ),
            ]
        )
        await db.commit()

        messages = await SessionRepository(db).messages("owned", 10)

        assert messages[0].params == {}
        assert messages[1].params == {}
    await engine.dispose()


# 验证持久化的 Python 工具结果能够转换为现有门户课程卡片参数。
async def test_messages_convert_python_tool_results_for_deployed_portal() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        db.add(ChatSession(id=1, session_id="owned", user_id=10, creater=10, updater=10))
        db.add(
            ChatMessage(
                session_id="owned",
                request_id="request-1",
                role="assistant",
                content="course answer",
                params={
                    "search_courses": {
                        "data": {"list": [{"id": "7"}, {"id": None}]}
                    }
                },
                sequence=1,
            )
        )
        await db.commit()

        messages = await SessionRepository(db).messages("owned", 10)

        assert messages[0].params == {"courseInfo_7": {"id": "7"}}


# 验证历史消息查询保留与实时 SSE 相同的公开展示参数。
async def test_messages_keep_same_public_params_as_realtime_sse() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    public_params = {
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
    async with sessions() as db:
        db.add(ChatSession(id=1, session_id="owned", user_id=10, creater=10, updater=10))
        db.add(
            ChatMessage(
                session_id="owned",
                request_id="request-1",
                role="assistant",
                content="order preview",
                params=public_params,
                sequence=1,
            )
        )
        await db.commit()

        messages = await SessionRepository(db).messages("owned", 10)

        assert messages[0].params == public_params
    await engine.dispose()


async def test_cursor_handles_new_messages_and_sparse_sequences():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        db.add(ChatSession(id=1, session_id="owned", user_id=10, creater=10, updater=10))
        repo = SessionRepository(db)
        for i in range(1, 206):
            db.add(ChatMessage(session_id="owned", request_id=str(i), sequence=i * 2,
                               role="user", content=str(i)))
        await db.commit()
        page = await repo.message_page("owned", 10, None, 100)
        assert page.next_before == 212
        db.add(ChatMessage(session_id="owned", request_id="new", sequence=412,
                           role="user", content="new"))
        await db.commit()
        items = page.items
        while page.next_before is not None:
            page = await repo.message_page("owned", 10, page.next_before, 100)
            items = page.items + items
        assert [row.content for row in items] == [str(n) for n in range(1, 206)]
        assert (await repo.messages("owned", 10))[:-1] == items
    await engine.dispose()
