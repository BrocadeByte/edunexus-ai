from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, Index, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin

ID_TYPE = BigInteger().with_variant(Integer, "sqlite")


class UserMemory(Base, TimestampMixin):
    """跨会话画像，每个用户每个维度只有一条当前值。"""
    __tablename__ = "user_memory"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    memory_key: Mapped[str] = mapped_column(String(48), primary_key=True)
    memory_value: Mapped[str] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(16))
    source_message_id: Mapped[int] = mapped_column(ID_TYPE)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)


class ChatSessionMemory(Base):
    # 每个用户的每段会话保存一行当前记忆；只更新这行，不按摘要批次新增记录。
    __tablename__ = "chat_session_memory"

    # 联合主键：把记忆限定在某个用户的某个会话中。
    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # 已合并的旧聊天摘要；聊天完整原文继续保存在 ChatMessage 中。
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # 正式进度书签 S：例如 12 表示已处理到第 12 条，之后从第 13 条读未摘要原文。
    summary_upto_sequence: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # 重要事实数组，包含内容、来源消息主键/序号、用户陈述或助手推测、话题状态。
    facts_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    # 超长消息尚未处理完时的临时摘要和字符偏移；不进入正式回答上下文。
    summary_staging_json: Mapped[dict | None] = mapped_column(JSON)
    # 业务代码提取的课程展示批次、明确选择及来源，与模型生成的摘要分别维护。
    business_state_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # 业务状态更新到的消息序号，与摘要进度 S 相互独立。
    business_state_upto_sequence: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # 更新时校验的版本号，防止旧结果覆盖新状态；不是摘要历史版本表。
    version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ChatSession(Base, TimestampMixin):
    __tablename__ = "chat_session"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=False)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    title: Mapped[str | None] = mapped_column(String(100))
    creater: Mapped[int | None] = mapped_column(BigInteger)
    updater: Mapped[int | None] = mapped_column(BigInteger)


class ChatMessage(Base):
    # 原文表：摘要成功后消息仍保留，用户查看历史或模型补查细节都从这里读取。
    __tablename__ = "chat_message"
    # 支持按会话和序号查找 (S, H]，避免每次从最早的消息开始读取。
    __table_args__ = (Index("idx_chat_message_session_sequence", "session_id", "sequence"),)

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)  # 同轮问答共用。
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # 0 表示无需处理，迁移前的历史消息默认不参与用户画像。
    memory_pending: Mapped[int | None] = mapped_column(
        Integer, index=True, server_default="0", deferred=True
    )
    agent_type: Mapped[str | None] = mapped_column(String(32))
    params: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)  # 会话内递增序号，与表主键不同。
    create_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class AgentRun(Base):
    # 记录一次回答请求的运行状态；摘要读取助手原文时用它判断是否完整完成。
    __tablename__ = "agent_run"

    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    route: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(100))
    # 只保存所有模型调用均可取得时的实际总用量，缺失时为 NULL，不填估算值。
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    error_message: Mapped[str | None] = mapped_column(Text)
    create_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    update_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ToolCallRecord(Base):
    __tablename__ = "tool_call_record"

    id: Mapped[int] = mapped_column(ID_TYPE, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    session_id: Mapped[str | None] = mapped_column(String(64), index=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    agent_type: Mapped[str | None] = mapped_column(String(32))
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    risk_level: Mapped[str | None] = mapped_column(String(32))
    arguments: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    arguments_hash: Mapped[str | None] = mapped_column(String(64))
    confirmation_id: Mapped[str | None] = mapped_column(String(64), index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    result_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    result_hash: Mapped[str | None] = mapped_column(String(64))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    create_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class ToolConfirmation(Base):
    __tablename__ = "tool_confirmation"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uk_tool_confirmation_idempotency"),)

    confirmation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(100), nullable=False)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    arguments: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    arguments_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    preview: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_message: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    create_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    update_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )
