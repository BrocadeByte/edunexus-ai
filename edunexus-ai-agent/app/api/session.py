import random
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import db_session
from app.core.config import Settings, get_settings
from app.core.security import CurrentUserId
from app.repositories.session import SessionRepository
from app.schemas.session import Example, MessagePage, MessageResponse, SessionResponse, SessionSummary

router = APIRouter(prefix="/session", tags=["session"])
DbSession = Annotated[AsyncSession, Depends(db_session)]
AppSettings = Annotated[Settings, Depends(get_settings)]


@router.post("")
async def create_session(
    db: DbSession,
    user_id: CurrentUserId,
    settings: AppSettings,
    n: int = Query(default=3, ge=1, le=10),
) -> SessionResponse:
    """处理接口请求并返回与 Java 服务兼容的响应。"""
    session_id = uuid4().hex
    await SessionRepository(db).create(session_id, user_id)
    examples = random.sample(settings.session_examples, min(n, len(settings.session_examples)))
    return SessionResponse(
        sessionId=session_id,
        title=settings.session_title,
        describe=settings.session_description,
        examples=[Example(**item) for item in examples],
    )


@router.get("/hot")
async def hot_examples(
    user_id: CurrentUserId,
    settings: AppSettings,
    n: int = Query(default=3, ge=1, le=10),
) -> list[Example]:
    """处理接口请求并返回与 Java 服务兼容的响应。"""
    del user_id
    examples = random.sample(settings.session_examples, min(n, len(settings.session_examples)))
    return [Example(**item) for item in examples]


@router.get("/history")
async def history(db: DbSession, user_id: CurrentUserId) -> dict[str, list[SessionSummary]]:
    """处理接口请求并返回与 Java 服务兼容的响应。"""
    return await SessionRepository(db).history(user_id)


@router.delete("/history")
async def delete_history(sessionId: str, request: Request, db: DbSession, user_id: CurrentUserId) -> None:
    """处理接口请求并返回与 Java 服务兼容的响应。"""
    repository = SessionRepository(db)
    await repository.require_owned(sessionId, user_id)
    await db.commit()
    store = request.app.state.run_store
    # 先通知摘要/回答任务停止并等待收尾，再争取删除执行权；仍被占用时 start 会拒绝。
    await store.stop_and_wait(sessionId)
    deletion_id = "delete-" + uuid4().hex
    await store.start(sessionId, deletion_id)
    try:
        async def guard():
            """删除提交前再次确认执行权，防止旧请求在删除后重新写入摘要。"""
            await store.assert_owner(sessionId, deletion_id)
        repository.write_guard = guard
        await repository.delete(sessionId, user_id)
    finally:
        await store.finish(sessionId, deletion_id)


@router.put("/history")
async def rename_history(
    sessionId: str,
    title: str,
    db: DbSession,
    user_id: CurrentUserId,
) -> None:
    """处理接口请求并返回与 Java 服务兼容的响应。"""
    await SessionRepository(db).rename(sessionId, title, user_id)


@router.get("/{session_id}")
async def messages(session_id: str, db: DbSession, user_id: CurrentUserId) -> list[MessageResponse]:
    """处理接口请求并返回与 Java 服务兼容的响应。"""
    return await SessionRepository(db).messages(session_id, user_id)


@router.get("/{session_id}/messages")
async def message_page(
    session_id: str, db: DbSession, user_id: CurrentUserId,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> MessagePage:
    """首次省略 before，后续传上页 nextBefore，直到其为空。"""
    return await SessionRepository(db).message_page(session_id, user_id, before, limit)
