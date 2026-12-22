"""Add phase C conversation persistence tables."""
from alembic import op
import sqlalchemy as sa

revision = "20260720_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建阶段 C 所需的消息、运行和工具记录表。"""
    op.create_table("chat_message", sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False), sa.Column("session_id", sa.String(64), nullable=False), sa.Column("request_id", sa.String(64), nullable=False), sa.Column("role", sa.String(16), nullable=False), sa.Column("content", sa.Text(), nullable=False), sa.Column("agent_type", sa.String(32)), sa.Column("params", sa.JSON()), sa.Column("sequence", sa.Integer(), nullable=False), sa.Column("create_time", sa.DateTime(), server_default=sa.func.now(), nullable=False), sa.PrimaryKeyConstraint("id"))
    op.create_index("idx_chat_message_session_sequence", "chat_message", ["session_id", "sequence"])
    op.create_index("ix_chat_message_request_id", "chat_message", ["request_id"])
    op.create_table("agent_run", sa.Column("request_id", sa.String(64), nullable=False), sa.Column("session_id", sa.String(64), nullable=False), sa.Column("user_id", sa.BigInteger(), nullable=False), sa.Column("status", sa.String(20), nullable=False), sa.Column("route", sa.String(32)), sa.Column("model", sa.String(100)), sa.Column("prompt_tokens", sa.Integer()), sa.Column("completion_tokens", sa.Integer()), sa.Column("latency_ms", sa.Integer()), sa.Column("error_message", sa.Text()), sa.Column("create_time", sa.DateTime(), server_default=sa.func.now(), nullable=False), sa.Column("update_time", sa.DateTime(), server_default=sa.func.now(), nullable=False), sa.PrimaryKeyConstraint("request_id"))
    op.create_index("ix_agent_run_session_id", "agent_run", ["session_id"])
    op.create_table("tool_call_record", sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False), sa.Column("request_id", sa.String(64), nullable=False), sa.Column("tool_name", sa.String(100), nullable=False), sa.Column("arguments", sa.JSON()), sa.Column("status", sa.String(20), nullable=False), sa.Column("latency_ms", sa.Integer()), sa.Column("error_message", sa.Text()), sa.Column("create_time", sa.DateTime(), server_default=sa.func.now(), nullable=False), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_tool_call_record_request_id", "tool_call_record", ["request_id"])


def downgrade() -> None:
    """按依赖顺序删除阶段 C 新增的数据表。"""
    op.drop_table("tool_call_record")
    op.drop_table("agent_run")
    op.drop_table("chat_message")
