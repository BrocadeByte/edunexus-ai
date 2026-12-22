"""摘要的数据库操作：校验用户归属、有界读取原文、按版本更新会话记忆。

chat_message 保存完整原文，chat_session_memory 保存当前摘要和进度书签。
这里的 after/upto 都是会话内消息序号；message_id 则是原文表主键。
"""
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import case, func, literal, or_, select, update

from app.db.models import AgentRun, ChatMessage, ChatSessionMemory


@dataclass
class MemorySnapshot:
    """从摘要表复制出来的数据快照，供模型处理期间使用，不保持数据库事务。"""

    summary: str = ""
    summary_upto_sequence: int = 0
    facts_json: list = field(default_factory=list)
    summary_staging_json: dict | None = None
    business_state_json: dict = field(default_factory=dict)
    business_state_upto_sequence: int = 0
    version: int = 0


class MemoryRepository:
    """负责一个用户、一个会话的摘要读写和历史原文查询。"""

    def __init__(self, sessions, session_id: str, user_id: int):
        """接收 ChatService 传入的 SessionRepository 对象及当前会话、用户编号。

        sessions 不是聊天会话编号，而是 SessionRepository(db) 创建的仓库对象。
        ChatService 中的 self.repository 传到这里，成为参数 sessions。
        """
        self.sessions = sessions
        # 复用 SessionRepository 持有的数据库会话；这里不会创建新的数据库连接。
        self.db = sessions.db
        self.session_id = session_id
        self.user_id = user_id

    async def boundary(self) -> int:
        """获取当前会话最大的消息序号 H；由调用方在保存本轮问题之前调用，空会话返回 0。"""
        await self.sessions.require_owned(self.session_id, self.user_id)
        value = await self.db.scalar(select(func.max(ChatMessage.sequence)).where(
            ChatMessage.session_id == self.session_id
        ))
        await self.db.commit()
        return value or 0

    async def load(self) -> MemorySnapshot:
        """读取当前用户的会话记忆；没有记录时返回空摘要、S=0 的快照，不在此创建记录。"""
        await self.sessions.require_owned(self.session_id, self.user_id)
        row = await self.db.get(ChatSessionMemory, (self.user_id, self.session_id),
                                populate_existing=True)
        result = MemorySnapshot(**{key: getattr(row, key) for key in
                                   MemorySnapshot.__dataclass_fields__}) if row else MemorySnapshot()
        # 读完即结束事务，避免等待外部模型生成摘要时一直占着数据库事务。
        await self.db.commit()
        return result

    async def ensure(self) -> None:
        """确保摘要表有当前会话的一行记录；先锁会话，再检查和创建，已有记录保持不变。"""
        await self.sessions.lock_owned(self.session_id, self.user_id)
        if await self.db.get(ChatSessionMemory, (self.user_id, self.session_id)) is None:
            self.db.add(ChatSessionMemory(user_id=self.user_id, session_id=self.session_id))
        await self.sessions.commit_owned()

    async def save_summary(self, old: MemorySnapshot, summary: str, facts: list, upto: int) -> bool:
        """把新摘要、事实、书签 upto 一起提交，成功返回 True，版本冲突返回 False。

        old 是生成摘要之前读取的快照。只允许从 old 的进度继续向前，
        例如从 S=0 更新到 12；不会删除或重新编号任何原始消息。
        """
        if upto <= old.summary_upto_sequence:
            raise ValueError("summary cursor must advance")
        await self.sessions.lock_owned(self.session_id, self.user_id)
        # 同时匹配用户、会话、旧版本和旧书签，避免较早生成的结果覆盖较新的记忆。
        result = await self.db.execute(update(ChatSessionMemory).where(
            ChatSessionMemory.user_id == self.user_id,
            ChatSessionMemory.session_id == self.session_id,
            ChatSessionMemory.version == old.version,
            ChatSessionMemory.summary_upto_sequence == old.summary_upto_sequence,
        ).values(summary=summary, facts_json=facts, summary_upto_sequence=upto, summary_staging_json=None,
                 version=old.version + 1, updated_at=datetime.now()))
        await self.sessions.commit_owned()
        return result.rowcount == 1

    async def save_staging(self, old: MemorySnapshot, staged: dict) -> bool:
        """保存长消息的片段进度：消息主键、字符偏移、临时摘要和事实，不推进正式 S。

        下一次请求可从 offset 继续，整条消息处理完成后由 save_summary 清除暂存。
        """
        await self.sessions.lock_owned(self.session_id, self.user_id)
        result = await self.db.execute(update(ChatSessionMemory).where(
            ChatSessionMemory.user_id == self.user_id,
            ChatSessionMemory.session_id == self.session_id,
            ChatSessionMemory.version == old.version,
            ChatSessionMemory.summary_upto_sequence == old.summary_upto_sequence,
        ).values(summary_staging_json=staged, version=old.version + 1, updated_at=datetime.now()))
        await self.sessions.commit_owned()
        return result.rowcount == 1

    async def save_business(self, state: dict, sequence: int) -> None:
        """更新业务状态及其独立进度，参与最终助手消息的事务，这里不自行提交。"""
        row = await self.db.get(ChatSessionMemory, (self.user_id, self.session_id),
                                populate_existing=True)
        if row is None:
            row = ChatSessionMemory(user_id=self.user_id, session_id=self.session_id,
                                    business_state_upto_sequence=0, version=0)
            self.db.add(row)
        if sequence > row.business_state_upto_sequence:
            row.business_state_json = state
            row.business_state_upto_sequence = sequence
            row.version += 1

    def _query(self, chars: int, offset: int = 0):
        """构造原文查询，读取指定字符片段并关联运行状态；调用方负责先校验用户归属。"""
        # Python 偏移从 0 开始，数据库 SUBSTR 从 1 开始；字符长度不能用 MySQL 字节长度代替。
        return select(
            ChatMessage.id.label("message_id"), ChatMessage.sequence,
            ChatMessage.request_id, ChatMessage.role,
            func.substr(ChatMessage.content, offset + 1, chars).label("content"),
            (func.length(ChatMessage.content) if self.db.bind.dialect.name == "sqlite"
             else func.char_length(ChatMessage.content)).label("content_length"),
            ChatMessage.create_time,
            AgentRun.status.label("run_status"),
        ).outerjoin(AgentRun, (AgentRun.request_id == ChatMessage.request_id)
                    & (AgentRun.session_id == self.session_id)
                    & (AgentRun.user_id == self.user_id)).where(
            ChatMessage.session_id == self.session_id)

    async def neighbors(self, sequences: set[int], chars: int) -> list[dict]:
        """一次取回补查命中的相邻片段，保留租户与会话边界。"""
        await self.sessions.require_owned(self.session_id, self.user_id)
        query = self._query(chars, 0).where(ChatMessage.sequence.in_(sequences))
        rows = (await self.db.execute(query)).mappings().all()
        result = [self._message(dict(row), 0) for row in rows]
        await self.db.commit()
        return result

    async def page(self, after: int, upto: int, limit: int, chars: int,
                   *, descending: bool = False, offset: int = 0) -> list[dict]:
        """读取 (after, upto] 原文，如 after=12、upto=20 就读取 13～20。

        limit 限制消息条数，chars 限制每条读取字符数，offset 用于续读长消息。
        descending=True 从最新消息往回取，返回顺序也为倒序。
        """
        await self.sessions.require_owned(self.session_id, self.user_id)
        query = self._query(chars, offset).where(
            ChatMessage.sequence > after, ChatMessage.sequence <= upto
        ).order_by(ChatMessage.sequence.desc() if descending else ChatMessage.sequence).limit(limit)
        rows = (await self.db.execute(query)).mappings().all()
        result = [self._message(dict(row), offset) for row in rows]
        await self.db.commit()
        return result

    @staticmethod
    def _message(row: dict, offset: int) -> dict:
        """给数据库结果补充可序列化时间、消息完成状态和片段标记。"""
        row["create_time"] = row["create_time"].isoformat()
        # 旧助手消息没有运行记录时，不能推断其回答或相关业务已完整完成。
        row["status"] = "USER_STATEMENT" if row["role"] == "user" else (
            "COMPLETED" if row["run_status"] == "COMPLETED" else "INCOMPLETE_OR_UNKNOWN"
        )
        row["offset"] = offset
        # 从中间读取的片段即使已经读到末尾，也不代表整条原文，因此仍标记 truncated。
        row["truncated"] = offset > 0 or len(row["content"]) < row["content_length"]
        return row

    async def search(self, *, upto: int, keywords: list[str], message_ids: list[int],
                     sequence_from: int, sequence_to: int, created_after: datetime | None,
                     created_before: datetime | None, limit: int, chars: int,
                      content_offset: int = 0) -> list[dict]:
        """在所属会话中按关键词、消息主键、序号或时间补查原文，结果不会超过历史上界 upto。"""
        await self.sessions.require_owned(self.session_id, self.user_id)
        excerpt_offset = literal(content_offset)
        if keywords:
            # 关键词可能在长消息中间，让返回片段靠近最早命中的关键词，而非总取开头。
            position = func.nullif(func.instr(ChatMessage.content, keywords[0]), 0)
            for word in keywords[1:]:
                other = func.nullif(func.instr(ChatMessage.content, word), 0)
                position = case((position.is_(None), other), (other.is_(None), position),
                                (position < other, position), else_=other)
            excerpt_offset = case((position > chars // 3, position - chars // 3), else_=0)
        query = self._query(chars, excerpt_offset).add_columns(excerpt_offset.label("matched_offset")).where(
            ChatMessage.sequence >= max(1, sequence_from),
            ChatMessage.sequence <= min(upto, sequence_to),
        )
        if message_ids:
            query = query.where(ChatMessage.id.in_(message_ids))
        if keywords:
            # 使用参数化的字面子串匹配，转义通配符；这里没有使用向量或全文检索。
            query = query.where(or_(*(ChatMessage.content.contains(word, autoescape=True)
                                     for word in keywords)))
        if created_after:
            query = query.where(ChatMessage.create_time >= created_after)
        if created_before:
            query = query.where(ChatMessage.create_time <= created_before)
        rows = (await self.db.execute(query.order_by(ChatMessage.sequence.desc()).limit(limit))).mappings().all()
        result = [self._message(dict(row), row["matched_offset"]) for row in rows]
        await self.db.commit()
        return result
