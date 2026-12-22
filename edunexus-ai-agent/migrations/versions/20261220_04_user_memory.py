"""User-scoped learning preferences. Existing conversations stay out of extraction."""

from alembic import op
import sqlalchemy as sa

revision = "20261220_04"
down_revision = "20260904_03"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "user_memory",
        sa.Column("user_id", sa.BigInteger(), primary_key=True),
        sa.Column("memory_key", sa.String(48), primary_key=True),
        sa.Column("memory_value", sa.String(100), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column(
            "source_message_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime()),
        sa.Column("create_time", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("update_time", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )
    op.add_column("chat_message", sa.Column("memory_pending", sa.Integer(), server_default="0"))
    op.create_index("ix_chat_message_memory_pending", "chat_message", ["memory_pending"])


def downgrade():
    op.drop_index("ix_chat_message_memory_pending", table_name="chat_message")
    op.drop_column("chat_message", "memory_pending")
    op.drop_table("user_memory")
