"""Distinguish ordinary member conversations and their workspace-free receipts."""

import sqlalchemy as sa
from alembic import op

revision = "20261123_0033"
down_revision = "20261123_0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("mode", sa.String(32), nullable=True))
    with op.batch_alter_table("protected_attempts") as batch:
        batch.alter_column("workspace_id", existing_type=sa.Integer(), existing_nullable=False, nullable=True)


def downgrade() -> None:
    raise RuntimeError("Member chat history requires an explicit rollback plan")
