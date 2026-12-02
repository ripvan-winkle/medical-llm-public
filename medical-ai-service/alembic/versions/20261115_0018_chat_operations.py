"""Persist user-scoped chat operation identity and terminal state."""
from alembic import op
import sqlalchemy as sa

revision = "20261115_0018"
down_revision = "20261031_0017"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "chat_operations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("operation_id", sa.String(64), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("conversation_id", sa.Integer(), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_message_id", sa.Integer(), sa.ForeignKey("messages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "operation_id", name="uq_chat_operation_user_key"),
    )
    op.create_index("ix_chat_operations_user_id", "chat_operations", ["user_id"])


def downgrade():
    op.drop_index("ix_chat_operations_user_id", table_name="chat_operations")
    op.drop_table("chat_operations")
