"""add conversation archive and delete fields

Revision ID: 20260621_0001
Revises: 20260609_0001
Create Date: 2026-06-21 00:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260621_0001"
down_revision: Union[str, None] = "20260609_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("is_archived", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("conversations", sa.Column("deleted_at", sa.DateTime(), nullable=True))
    op.create_index(op.f("ix_conversations_is_archived"), "conversations", ["is_archived"], unique=False)
    op.alter_column("conversations", "is_archived", server_default=None)


def downgrade() -> None:
    op.drop_index(op.f("ix_conversations_is_archived"), table_name="conversations")
    op.drop_column("conversations", "deleted_at")
    op.drop_column("conversations", "is_archived")
