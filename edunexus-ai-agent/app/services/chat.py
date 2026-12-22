import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import suppress
from typing import Any
from uuid import uuid4

import structlog
from anyio import CancelScope

from app.core.config import Settings
from app.core.errors import AiAgentError, ModelUnavailableError
from app.graph.state import AgentState
from app.memory.budget import (
    BudgetedModel,
    ContextBudget,
    ContextOverflow,
    RequestUsage,
    request_usage,
)
from app.memory.run_store import LeaseLostError, RunStore
from app.repositories.session import SessionRepository
from app.schemas.chat import ChatEvent, ChatRequest
from app.services.chat_lifecycle import RunGuard, StopRequested
from app.services.chat_run import ChatRun

logger = structlog.get_logger(__name__)


class ChatService:
    def __init__(
        self,
        graph: Any,
        run_store: RunStore,
        repository: SessionRepository | None = None,
        model_name: str = "unknown",
        history_max_messages: int = 10,
        settings: Settings | None = None,
        summary_model: Any | None = None,
        budget: ContextBudget | None = None,
    ) -> None:
        """由接口层注入图、运行管理器、SessionRepository、摘要模型和预算。

        repository 来自 SessionRepository(db)，后面再传给 MemoryRepository。
        summary_model 负责内部总结，生成的摘要不作为聊天回答发送给用户。
        """
        self.graph = graph
        self.run_store = run_store
        self.repository = repository
        self.model_name = model_name
        self.history_max_messages = history_max_messages
        self.settings = settings or Settings(_env_file=None)
        self.budget = budget or ContextBudget(self.settings)
        self.summary_model = (
            BudgetedModel(summary_model, self.budget)
            if summary_model is not None and not isinstance(summary_model, BudgetedModel)
            else summary_model
        )

    async def answer(self, request: ChatRequest, user_id: int) -> AgentState:
        """处理无持久会话的纯文本请求：检查输入预算，不读取或更新会话摘要。"""
        usage = RequestUsage(uuid4().hex)
        token = request_usage.set(usage)
        status = "FAILED"
        try:
            self.budget.fit([("human", request.question)], None, "answer")
            with usage.metrics.stage("graph"):
                result = await self.graph.ainvoke(
                    {
                        "request_id": usage.request_id,
                        "session_id": request.session_id,
                        "user_id": user_id,
                        "question": request.question,
                    }
                )
            status = "FAILED" if result.get("error") else "COMPLETED"
            return result
        except asyncio.CancelledError:
            status = "CANCELLED"
            raise
        except (ContextOverflow, ModelUnavailableError) as exc:
            return {"error": str(exc)}
        finally:
            request_usage.reset(token)
            usage.report(status)

    async def stream(self, request: ChatRequest, user_id: int) -> AsyncIterator[dict[str, str]]:
        """先准备摘要与历史，再运行回答图，最后保存原文并发送兼容现有前端的 SSE 事件。"""
        usage = RequestUsage(uuid4().hex)
        store = self.run_store
        run = graph = None
        try:
            with usage.metrics.stage("acquire"):
                event = await store.start(request.session_id, usage.request_id)
            guard = RunGuard(store, request.session_id, usage, event)
            run = ChatRun(self, request, user_id, usage, guard)
            output = run.output
            try:
                with usage.metrics.stage("prepare"):
                    await guard.wait(run.prepare())
                if run.memory_reply:
                    output.parts.append(run.memory_reply)
                    usage.metrics.chunk()
                    yield self._event(1001, run.memory_reply)
                else:
                    graph = self.graph.astream(run.state, stream_mode=["messages", "updates"])
                    iterator = graph.__aiter__()
                    with usage.metrics.stage("graph"):
                        while True:
                            try:
                                mode, data = await guard.wait(anext(iterator))
                            except StopAsyncIteration:
                                break
                            content = output.consume(mode, data)
                            if content:
                                usage.metrics.chunk()
                                yield self._event(1001, content)
                if output.error:
                    await run.persist("FAILED", output.error)
                    yield self._event(1004, output.error)
                else:
                    notice = output.order_notice()
                    if notice:
                        usage.metrics.chunk()
                        yield self._event(1001, notice)
                    await guard.wait(guard.active())
                    await run.persist("COMPLETED")
                    # 客户端收到业务卡片后即使断开，历史和业务状态也已经提交。
                    if output.params:
                        yield self._event(1003, output.params)
            except StopRequested:
                await run.cancel()
        except Exception as exc:
            logger.warning(
                "chat_stream_failed", request_id=usage.request_id, error=type(exc).__name__
            )
            if run and not run.status:
                await run.rollback()
                if not isinstance(exc, LeaseLostError):
                    with suppress(Exception):
                        await run.persist("FAILED", type(exc).__name__)
            yield self._event(
                1004,
                str(exc)
                if isinstance(exc, (ContextOverflow, AiAgentError))
                else "对话服务暂时不可用，请稍后重试",
            )
        finally:
            try:
                if run:
                    with usage.metrics.stage("cleanup"):
                        await self._close_run(run, graph)
            finally:
                usage.report(
                    run.status if run and run.status else "FAILED",
                    run.output.route if run else None,
                )
        yield self._event(1002)

    async def _close_run(self, run, graph):
        """断连时等待收尾完成，避免请求级数据库连接提前关闭。"""

        async def cleanup():
            try:
                await run.guard.close()
                if graph is not None:
                    with suppress(Exception, asyncio.CancelledError):
                        await graph.aclose()
                if not run.status:
                    try:
                        await run.cancel()
                    except Exception:
                        logger.warning(
                            "chat_cancel_persistence_failed", request_id=run.usage.request_id
                        )
                        await run.rollback()
            finally:
                await self.run_store.finish(run.request.session_id, run.usage.request_id)

        # SSE 的 AnyIO 取消域可能在每个 await 重复取消，屏蔽至请求级会话收尾。
        with CancelScope(shield=True):
            task = asyncio.create_task(cleanup())
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                raise

    # 按聊天事件字段别名序列化 SSE 数据，并保留中文字符。
    @staticmethod
    def _event(event_type: int, event_data: Any | None = None) -> dict[str, str]:
        payload = ChatEvent(eventType=event_type, eventData=event_data)
        return {"data": json.dumps(payload.model_dump(by_alias=True), ensure_ascii=False)}
