"""Add session-scoped incremental memory; preserve all original messages."""
# 新增会话摘要表，保留全部聊天原文；字段含义参见 app/db/models.py 的 ChatSessionMemory。
# 上方说明由 Alembic 读取为迁移日志标题，保留原值，中文解释使用普通注释。
from alembic import op
import sqlalchemy as sa

revision = "20260904_03"
down_revision = "20260722_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建每个用户、每段会话唯一的记忆行结构，不在迁移时扫描或总结旧聊天。"""
    op.create_table(
        "chat_session_memory",
        sa.Column("user_id", sa.BigInteger(), primary_key=True),
        sa.Column("session_id", sa.String(64), primary_key=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("summary_upto_sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("facts_json", sa.JSON(), nullable=False),
        sa.Column("summary_staging_json", sa.JSON()),
        sa.Column("business_state_json", sa.JSON(), nullable=False),
        sa.Column("business_state_upto_sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    """回退本次迁移会删除摘要表及其数据，chat_message 中的原文仍保留。"""
    op.drop_table("chat_session_memory")
