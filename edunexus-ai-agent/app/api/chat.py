import json
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse, ServerSentEvent

from app.api.dependencies import db_session
from app.core.config import get_settings
from app.core.security import CurrentUserId
from app.repositories.session import SessionRepository
from app.schemas.chat import ChatEvent, ChatRequest
from app.services.chat import ChatService

router = APIRouter(prefix="/chat", tags=["chat"])
# FastAPI 调用 db_session 提供数据库会话，再交给 SessionRepository 使用。
DbSession = Annotated[AsyncSession, Depends(db_session)]


def heartbeat_event() -> ServerSentEvent:
    """Keep SSE connections alive with a payload the current client can parse."""
    payload = ChatEvent(eventType=1001, eventData="")
    return ServerSentEvent(
        data=json.dumps(payload.model_dump(by_alias=True), ensure_ascii=False)
    )


def service(request: Request, db: AsyncSession | None = None) -> ChatService:
    """组装聊天服务依赖：数据库会话 → SessionRepository → ChatService。"""
    return ChatService(
        request.app.state.graph,
        request.app.state.run_store,
        SessionRepository(db) if db else None,  # 成为 ChatService 的 self.repository。
        get_settings().chat_model,
        get_settings().chat_history_max_messages,
        settings=get_settings(),
        summary_model=getattr(request.app.state, "context_model", None),
        budget=getattr(request.app.state, "context_budget", None),
    )


@router.post("")
async def chat(payload: ChatRequest, request: Request, db: DbSession, user_id: CurrentUserId) -> EventSourceResponse:
    """处理接口请求并返回与 Java 服务兼容的响应。"""
    await SessionRepository(db).require_owned(payload.session_id, user_id)

    async def stream_with_session() -> AsyncIterator[dict[str, str]]:
        """让数据库会话覆盖摘要准备、流式回答和最终消息保存的全过程。"""
        # SSE 响应在路由返回后才消费生成器，单独持有会话以覆盖整个流生命周期。
        async with request.app.state.database.session_factory() as stream_db:
            chat_stream = service(request, stream_db).stream(payload, user_id)
            async with aclosing(chat_stream):
                async for event in chat_stream:
                    yield event

    return EventSourceResponse(
        stream_with_session(),
        ping=10,
        ping_message_factory=heartbeat_event,
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/stop")
async def stop(sessionId: str, request: Request, db: DbSession, user_id: CurrentUserId) -> None:
    """处理接口请求并返回与 Java 服务兼容的响应。"""
    await SessionRepository(db).require_owned(sessionId, user_id)
    await request.app.state.run_store.stop_and_wait(sessionId)


@router.post("/text", response_class=PlainTextResponse)
async def chat_text(request: Request, user_id: CurrentUserId, question: Annotated[str, Body(media_type="text/plain")]) -> str:
    """处理接口请求并返回与 Java 服务兼容的响应。"""
    # service 未传 db，因此此接口只检查模型预算，不保存原文或使用持久摘要。
    result = await service(request).answer(ChatRequest(question=question, sessionId="text-" + str(user_id)), user_id)
    return result.get("answer") or result.get("error") or ""


@router.get("/templates")
async def templates(user_id: CurrentUserId) -> dict[str, str]:
    """处理接口请求并返回与 Java 服务兼容的响应。"""
    del user_id
    return {
        "associationalWord": "根据关键词 $input 生成 3 个相关问题",
        "helpedWrite": "根据主题完成写作：$input",
        "continuedWrite": "保持上下文风格续写：$input",
        "polish": "优化以下文本的表达：$input",
        "streamline": "提炼以下文本的核心信息：$input",
    }
