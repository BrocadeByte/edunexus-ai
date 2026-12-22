"""Add governed tool calling audit and confirmation storage."""

from alembic import op
import sqlalchemy as sa

revision = "20260722_02"
down_revision = "20260720_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """扩展工具审计字段并创建写操作确认记录表。"""
    for name, type_ in (
        ("session_id", sa.String(64)), ("user_id", sa.BigInteger()),
        ("agent_type", sa.String(32)), ("risk_level", sa.String(32)),
        ("arguments_hash", sa.String(64)), ("confirmation_id", sa.String(64)),
        ("idempotency_key", sa.String(100)), ("result_summary", sa.JSON()),
        ("result_hash", sa.String(64)), ("error_code", sa.String(64)),
    ):
        op.add_column("tool_call_record", sa.Column(name, type_))
    op.create_index("ix_tool_call_record_session_id", "tool_call_record", ["session_id"])
    op.create_index("ix_tool_call_record_user_id", "tool_call_record", ["user_id"])
    op.create_index("ix_tool_call_record_confirmation_id", "tool_call_record", ["confirmation_id"])
    op.create_table(
        "tool_confirmation",
        sa.Column("confirmation_id", sa.String(64), primary_key=True),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("session_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("tool_name", sa.String(100), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("arguments", sa.JSON(), nullable=False),
        sa.Column("arguments_hash", sa.String(64), nullable=False),
        sa.Column("preview", sa.JSON()),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("error_message", sa.Text()),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("create_time", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("update_time", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uk_tool_confirmation_idempotency"),
    )
    for column in ("request_id", "session_id", "user_id", "expires_at"):
        op.create_index(f"ix_tool_confirmation_{column}", "tool_confirmation", [column])


def downgrade() -> None:
    """删除确认表并回退本阶段新增的工具审计字段。"""
    op.drop_table("tool_confirmation")
    for index in ("confirmation_id", "user_id", "session_id"):
        op.drop_index(f"ix_tool_call_record_{index}", table_name="tool_call_record")
    for column in (
        "error_code", "result_hash", "result_summary", "idempotency_key",
        "confirmation_id", "arguments_hash", "risk_level", "agent_type", "user_id", "session_id",
    ):
        op.drop_column("tool_call_record", column)