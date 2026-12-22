"""单轮会话的上下文准备、写入边界与结束状态。"""

from datetime import datetime

from app.graph.routing import match_shortcut
from app.memory import long_term
from app.memory.business import prepare_business_state
from app.memory.context import ContextBuilder
from app.memory.retrieval import HistoryRetriever
from app.repositories.memory import MemoryRepository
from app.services.chat_stream import StreamOutput


class ChatRun:
    def __init__(self, service, request, user_id, usage, guard):
        self.service, self.request, self.user_id = service, request, user_id
        self.repo = service.repository
        self.usage, self.guard = usage, guard
        self.usage.guard = guard.active
        self.output = StreamOutput()
        self.started = False
        self.status = None
        self.old_business = {}
        self.memory_reply = None
        self.state = dict(
            request_id=usage.request_id,
            session_id=request.session_id,
            user_id=user_id,
            question=request.question,
            history=[],
        )

    async def prepare(self):
        request, service, repo = self.request, self.service, self.repo
        service.budget.fit([("human", request.question)], None, "answer")
        if not repo:
            return
        repo.write_guard = self.guard.owner
        await repo.start_run(
            self.usage.request_id, request.session_id, self.user_id, service.model_name
        )
        self.started = True
        memory = None
        if service.settings.context_memory_enabled:
            # 在写入当前问题之前固定历史上界。
            memory = MemoryRepository(repo, request.session_id, self.user_id)
            upto = await memory.boundary()
            snapshot = await memory.load()
            self.old_business = snapshot.business_state_json
        else:
            self.state["history"] = await repo.recent_context(
                request.session_id, self.user_id, service.history_max_messages
            )
        await self.guard.active()
        enabled = service.settings.long_term_memory_enabled
        text = request.question.strip()
        explicit = enabled and long_term.EXPLICIT.match(text)
        message = await repo.add_message(
            request.session_id,
            self.user_id,
            self.usage.request_id,
            "user",
            request.question,
            commit=False,
            memory_pending=bool(enabled and not explicit),
        )
        redis = service.run_store.redis
        facts = long_term.extract(text) if explicit else {}
        if facts:
            await long_term.save(
                repo.db, self.user_id, message.id, facts, "explicit", datetime.now()
            )
        # touch 提交本轮用户消息及显式记忆，提交失败不会发送“已记住”。
        await repo.touch(request.session_id, request.question, self.user_id)
        if explicit:
            if facts:
                await long_term.invalidate(redis, self.user_id)
            remainder = long_term.EXPLICIT.sub("", text)
            if not any(
                word in remainder
                for word in (
                    "?",
                    "？",
                    "推荐",
                    "帮我",
                    "请问",
                    "怎么",
                    "能否",
                    "制定",
                    "给我",
                    "什么",
                )
            ):
                self.memory_reply = (
                    "已记住：" + "；".join(facts.values())
                    if facts
                    else "这条内容没有保存。请明确说明你的学习方向、目标、习惯或偏好。"
                )
                return
            self.state["memory_saved"] = list(facts.values())
        if match_shortcut(request.question):
            return
        summary = None
        if memory:
            builder = ContextBuilder(
                memory, service.settings, service.summary_model, service.budget
            )
            with self.usage.metrics.stage("context"):
                bundle = await builder.build(request.question, upto)
            self.usage.retriever = HistoryRetriever(
                memory, bundle, service.settings, service.budget.counter
            )
            with self.usage.metrics.stage("preflight"):
                await self.usage.retriever.preflight(request.question)
            self.state["context_bundle"] = bundle
            if enabled and bundle.summary_upto > snapshot.summary_upto_sequence:
                summary = (request.session_id, bundle.summary_upto)
        if enabled:
            self.state["profile"] = await long_term.for_answer(repo.db, redis, self.user_id, summary)

    async def rollback(self):
        if getattr(self.repo, "db", None) is not None:
            await self.repo.db.rollback()

    async def persist(self, status, error=None):
        """助手原文、业务卡片及运行状态由 finish_run 一次提交。"""
        if self.status is not None:
            return
        with self.usage.metrics.stage("persist"):
            await self._save(status, error)
        self.status = status

    async def _save(self, status, error):
        if self.repo and self.started:
            await self.guard.owner()
            output = self.output
            answer = "".join(output.parts)
            params = output.params if status == "COMPLETED" else None
            if status != "FAILED" and (answer or params):
                business = None
                if self.service.settings.context_memory_enabled and status == "COMPLETED":
                    business = prepare_business_state(
                        self.old_business, params, self.request.question
                    )
                await self.repo.add_message(
                    self.request.session_id,
                    self.user_id,
                    self.usage.request_id,
                    "assistant",
                    answer,
                    output.route,
                    params,
                    business_state=business,
                    commit=False,
                )
            prompt, completion = self.usage.totals()
            await self.repo.finish_run(
                self.usage.request_id,
                status,
                output.route,
                error,
                prompt_tokens=prompt,
                completion_tokens=completion,
            )

    async def cancel(self):
        await self.rollback()
        await self.persist("CANCELLED")
