"""add message feedbacks

Revision ID: 20260627_0001
Revises: 20260622_0002
Create Date: 2026-06-27 00:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260627_0001"
down_revision: Union[str, None] = "20260622_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "message_feedbacks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("team_value", sa.String(length=64), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=True),
        sa.Column("message_id", sa.Integer(), nullable=True),
        sa.Column("feedback_type", sa.String(length=16), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("citations", sa.JSON(), nullable=True),
        sa.Column("chat_mode", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("feedback_type IN ('positive', 'negative')", name="ck_message_feedbacks_type"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"]),
        sa.ForeignKeyConstraint(["message_id"], ["messages.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_message_feedbacks_id"), "message_feedbacks", ["id"], unique=False)
    op.create_index(op.f("ix_message_feedbacks_user_id"), "message_feedbacks", ["user_id"], unique=False)
    op.create_index(op.f("ix_message_feedbacks_team_value"), "message_feedbacks", ["team_value"], unique=False)
    op.create_index(op.f("ix_message_feedbacks_conversation_id"), "message_feedbacks", ["conversation_id"], unique=False)
    op.create_index(op.f("ix_message_feedbacks_message_id"), "message_feedbacks", ["message_id"], unique=False)
    op.create_index(op.f("ix_message_feedbacks_feedback_type"), "message_feedbacks", ["feedback_type"], unique=False)
    op.create_index(op.f("ix_message_feedbacks_created_at"), "message_feedbacks", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_message_feedbacks_created_at"), table_name="message_feedbacks")
    op.drop_index(op.f("ix_message_feedbacks_feedback_type"), table_name="message_feedbacks")
    op.drop_index(op.f("ix_message_feedbacks_message_id"), table_name="message_feedbacks")
    op.drop_index(op.f("ix_message_feedbacks_conversation_id"), table_name="message_feedbacks")
    op.drop_index(op.f("ix_message_feedbacks_team_value"), table_name="message_feedbacks")
    op.drop_index(op.f("ix_message_feedbacks_user_id"), table_name="message_feedbacks")
    op.drop_index(op.f("ix_message_feedbacks_id"), table_name="message_feedbacks")
    op.drop_table("message_feedbacks")
