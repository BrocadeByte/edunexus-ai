from collections import defaultdict
from datetime import datetime
from secrets import randbits

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.db.models import AgentRun, ChatMessage, ChatSession, ChatSessionMemory
from app.schemas.session import MessagePage, MessageResponse, SessionSummary
from app.services.frontend_params import frontend_tool_params


class SessionRepository:
    """会话、原文消息和运行记录的数据库仓库，也是 MemoryRepository 接收的 sessions。"""

    def __init__(self, db: AsyncSession) -> None:
        """接收接口层提供的数据库会话 db；随后记忆仓库会通过 sessions.db 复用它。"""
        self.db = db
        self.write_guard = None

    async def lock_owned(self, session_id: str, user_id: int) -> ChatSession:
        """校验会话属于当前用户并锁定会话行，保护消息序号分配和记忆更新。"""
        entity = await self.db.scalar(select(ChatSession).where(
            ChatSession.session_id == session_id, ChatSession.user_id == user_id
        ).with_for_update())
        if entity is None:
            raise NotFoundError("会话不存在")
        if self.write_guard:
            await self.write_guard()
        return entity

    async def commit_owned(self) -> None:
        """提交事务前再检查执行权，防止失去会话租约的旧请求继续写入。"""
        if self.write_guard:
            await self.write_guard()
        await self.db.commit()

    async def create(self, session_id: str, user_id: int) -> ChatSession:
        """创建会话归属记录；摘要记录在首次需要时由 MemoryRepository.ensure 创建。"""
        entity = ChatSession(
            id=randbits(63),
            session_id=session_id,
            user_id=user_id,
            creater=user_id,
            updater=user_id,
        )
        self.db.add(entity)
        await self.db.commit()
        return entity

    async def require_owned(self, session_id: str, user_id: int) -> ChatSession:
        """查询会话并强制校验其属于当前用户。"""
        entity = await self.db.scalar(
            select(ChatSession).where(
                ChatSession.session_id == session_id, ChatSession.user_id == user_id
            )
        )
        if entity is None:
            raise NotFoundError("会话不存在")
        return entity

    async def add_message(
        self,
        session_id: str,
        user_id: int,
        request_id: str,
        role: str,
        content: str,
        agent_type: str | None = None,
        params: dict | None = None,
        business_state: dict | None = None,
        commit: bool = True,
        memory_pending: bool = False,
    ) -> ChatMessage:
        """追加一条原文，分配会话内递增序号，可同时保存这条助手消息对应的业务状态。

        commit=False 时只写入当前事务，交给后续运行状态更新等操作一起提交。
        摘要压缩不会调用此方法删除或改写旧原文。
        """
        await self.lock_owned(session_id, user_id)
        # 持有会话行锁时计算 max(sequence)+1，摘要后仍沿用原来的消息编号。
        next_sequence = await self.db.scalar(
            select(func.coalesce(func.max(ChatMessage.sequence), 0) + 1).where(
                ChatMessage.session_id == session_id
            )
        )
        persisted_params = self._sanitize_persisted_params(params)
        if isinstance(persisted_params, dict):
            cards = frontend_tool_params(params)
            order = [value["id"] for key, value in cards.items() if key.startswith("courseInfo_")]
            if order:
                persisted_params = {**persisted_params, "_course_display_order": order}
        entity = ChatMessage(
            session_id=session_id,
            request_id=request_id,
            role=role,
            content=content,
            agent_type=agent_type,
            params=persisted_params,
            sequence=int(next_sequence or 1),
        )
        if memory_pending and role == "user":
            entity.memory_pending = 1
        self.db.add(entity)
        # flush 取得真实消息主键，供事实/业务状态追溯来源；此时尚未提交事务。
        await self.db.flush()
        if business_state is not None:
            from app.memory.business import finalize_business_state
            from app.repositories.memory import MemoryRepository
            await MemoryRepository(self, session_id, user_id).save_business(
                finalize_business_state(business_state, entity.id, entity.sequence), entity.sequence
            )
        if commit:
            await self.commit_owned()
        return entity

    async def start_run(self, request_id: str, session_id: str, user_id: int, model: str) -> None:
        """登记本次请求为 RUNNING；原文查询会关联此记录区分完整和未完成回答。"""
        await self.lock_owned(session_id, user_id)
        self.db.add(AgentRun(request_id=request_id, session_id=session_id, user_id=user_id, status="RUNNING", model=model))
        await self.commit_owned()

    async def finish_run(self, request_id: str, status: str, route: str | None = None, error: str | None = None,
                         prompt_tokens: int | None = None, completion_tokens: int | None = None) -> None:
        """保存最终运行状态与实际 token 总量，并提交同一事务中的助手原文和业务状态。"""
        await self.db.execute(
            update(AgentRun).where(AgentRun.request_id == request_id).values(
                status=status, route=route, error_message=error, update_time=datetime.now(),
                prompt_tokens=prompt_tokens, completion_tokens=completion_tokens
            )
        )
        await self.commit_owned()

    async def messages(self, session_id: str, user_id: int) -> list[MessageResponse]:
        """按序号返回界面展示用的完整历史；已摘要的原文也保留在结果中。"""
        await self.require_owned(session_id, user_id)
        query = self._history_query(session_id).order_by(ChatMessage.sequence)
        # 兼容旧列表协议，分批转换投影行，避免在内存中同时保留整批 ORM 对象。
        rows = await self.db.stream(query.execution_options(yield_per=100))
        try:
            return [self._response(row) async for row in rows]
        finally:
            await rows.close()

    @staticmethod
    def _history_query(session_id: str):
        return select(
            ChatMessage.sequence, ChatMessage.role, ChatMessage.content, ChatMessage.params
        ).where(ChatMessage.session_id == session_id, ChatMessage.role.in_(("user", "assistant")))

    async def message_page(
        self, session_id: str, user_id: int, before: int | None, limit: int
    ) -> MessagePage:
        """从最新消息向前翻页，页内按会话序号升序展示。"""
        await self.require_owned(session_id, user_id)
        query = self._history_query(session_id)
        if before is not None:
            query = query.where(ChatMessage.sequence < before)
        rows = (await self.db.execute(
            query.order_by(ChatMessage.sequence.desc()).limit(limit + 1)
        )).all()
        cursor = rows[limit - 1].sequence if len(rows) > limit else None
        return MessagePage(
            items=[self._response(row) for row in reversed(rows[:limit])], next_before=cursor
        )

    def _response(self, item) -> MessageResponse:
        return MessageResponse(
            type="USER" if item.role == "user" else "ASSISTANT",
            content=item.content,
            params=self._public_params(item.params) if item.role == "assistant" else None,
        )

    @classmethod
    def _sanitize_persisted_params(cls, value):
        """递归移除确认令牌，防止一次性凭证进入聊天历史。"""
        if isinstance(value, dict):
            return {
                key: cls._sanitize_persisted_params(item)
                for key, item in value.items()
                if key != "confirmationToken"
            }
        if isinstance(value, list):
            return [cls._sanitize_persisted_params(item) for item in value]
        return value
    @staticmethod
    def _public_params(params: dict | None) -> dict | None:
        """恢复公开展示参数，不向前端暴露仅供持久化使用的内部元数据。"""
        public = frontend_tool_params(params)
        order = (params or {}).get("_course_display_order", [])
        # MySQL 可能调整 JSON 对象键顺序，重新加载历史时用内部数组恢复服务端发送顺序。
        ordered = {f"courseInfo_{course_id}": public[f"courseInfo_{course_id}"]
                   for course_id in order if f"courseInfo_{course_id}" in public}
        return {**ordered, **public}
    async def recent_context(
        self, session_id: str, user_id: int, limit: int
    ) -> list[dict[str, str]]:
        """摘要功能关闭时使用的旧策略：取最新 limit 条原文，再按时间先后返回。"""
        await self.require_owned(session_id, user_id)
        if limit <= 0:
            return []
        entities = (
            await self.db.scalars(
                select(ChatMessage)
                .where(
                    ChatMessage.session_id == session_id,
                    ChatMessage.role.in_(("user", "assistant")),
                )
                .order_by(ChatMessage.sequence.desc())
                .limit(limit)
            )
        ).all()
        return [
            {"role": item.role, "content": item.content}
            for item in reversed(entities)
        ]
    async def history(self, user_id: int) -> dict[str, list[SessionSummary]]:
        """查询用户最近的会话列表并按日期分组；这里的会话列表不包含模型生成的摘要。"""
        entities = (await self.db.scalars(select(ChatSession).where(ChatSession.user_id == user_id, ChatSession.title.is_not(None)).order_by(ChatSession.update_time.desc()).limit(30))).all()
        groups: dict[str, list[SessionSummary]] = defaultdict(list)
        now = datetime.now().date()
        for entity in entities:
            days = abs((now - entity.update_time.date()).days)
            group = "当天" if days == 0 else "最近30天" if days <= 30 else "最近1年" if days <= 365 else "1年以上"
            groups[group].append(SessionSummary(sessionId=entity.session_id, title=entity.title or "", updateTime=entity.update_time))
        return dict(groups)

    async def rename(self, session_id: str, title: str, user_id: int) -> None:
        """校验归属后修改会话标题，不影响原文序号和摘要进度。"""
        await self.require_owned(session_id, user_id)
        await self.db.execute(update(ChatSession).where(ChatSession.session_id == session_id, ChatSession.user_id == user_id).values(title=title[:100], updater=user_id, update_time=datetime.now()))
        await self.db.commit()

    async def touch(self, session_id: str, title: str, user_id: int) -> None:
        """更新会话活动时间；没有标题时使用问题开头作为标题。"""
        entity = await self.lock_owned(session_id, user_id)
        entity.title = entity.title or title[:100]
        entity.update_time = datetime.now()
        entity.updater = user_id
        await self.commit_owned()

    async def delete(self, session_id: str, user_id: int) -> None:
        """删除会话及其摘要、运行记录和原文；调用方需先停止运行并取得删除执行权。"""
        await self.lock_owned(session_id, user_id)
        await self.db.execute(delete(ChatSessionMemory).where(
            ChatSessionMemory.session_id == session_id, ChatSessionMemory.user_id == user_id
        ))
        # 工具审计按既有规则保留，不随用户可见聊天记录一起删除。
        await self.db.execute(delete(AgentRun).where(
            AgentRun.session_id == session_id, AgentRun.user_id == user_id
        ))
        await self.db.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
        await self.db.execute(delete(ChatSession).where(ChatSession.session_id == session_id, ChatSession.user_id == user_id))
        await self.commit_owned()
