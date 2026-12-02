"""Add paper-scoped follow-ups.

Revision ID: 20260802_0010
Revises: 20260802_0009
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "20260802_0010"
down_revision: Union[str, None] = "20260802_0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    op.create_table("paper_follow_ups", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False), sa.Column("paper_id", sa.Integer(), sa.ForeignKey("papers.id", ondelete="CASCADE"), nullable=False), sa.Column("method_analysis_id", sa.Integer(), sa.ForeignKey("paper_method_analyses.id", ondelete="SET NULL")), sa.Column("fragment_id", sa.Integer(), sa.ForeignKey("paper_fragments.id", ondelete="SET NULL")), sa.Column("question", sa.Text(), nullable=False), sa.Column("answer", sa.Text(), nullable=False), sa.Column("status", sa.String(length=16), nullable=False), sa.Column("request_fingerprint", sa.String(length=64), nullable=False), sa.Column("created_at", sa.DateTime(), nullable=False), sa.UniqueConstraint("user_id", "paper_id", "request_fingerprint", name="uq_paper_follow_up_request"))

def downgrade() -> None:
    op.drop_table("paper_follow_ups")
