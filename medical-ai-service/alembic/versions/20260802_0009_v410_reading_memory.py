"""Add explicit paper reading memory.

Revision ID: 20260802_0009
Revises: 20260802_0008
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20260802_0009"
down_revision: Union[str, None] = "20260802_0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    op.create_table("paper_reading_memories", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False), sa.Column("paper_id", sa.Integer(), sa.ForeignKey("papers.id", ondelete="CASCADE"), nullable=False), sa.Column("last_route", sa.String(length=80)), sa.Column("last_anchor", sa.String(length=255)), sa.Column("read_fragment_ids", sa.JSON(), nullable=False), sa.Column("updated_at", sa.DateTime(), nullable=False), sa.UniqueConstraint("user_id", "paper_id", name="uq_paper_reading_memory_user_paper"))
    op.create_index("ix_paper_reading_memories_user_id", "paper_reading_memories", ["user_id"])
    op.create_index("ix_paper_reading_memories_paper_id", "paper_reading_memories", ["paper_id"])

def downgrade() -> None:
    op.drop_table("paper_reading_memories")
