"""Add traceable paper fragments and personal notes.

Revision ID: 20260729_0003
Revises: 20260729_0002
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260729_0003"
down_revision: Union[str, None] = "20260729_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "paper_fragments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("paper_id", sa.Integer(), nullable=False),
        sa.Column("source_key", sa.String(length=64), nullable=False),
        sa.Column("section_title", sa.String(length=255), nullable=False),
        sa.Column("page_start", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["paper_id"], ["papers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_paper_fragments_paper_source", "paper_fragments", ["paper_id", "source_key"], unique=True)
    op.create_index("ix_paper_fragments_paper", "paper_fragments", ["paper_id"])
    op.create_table(
        "paper_fragment_drafts",
        sa.Column("fragment_id", sa.Integer(), nullable=False),
        sa.Column("translation", sa.Text(), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=True),
        sa.Column("terms", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["fragment_id"], ["paper_fragments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("fragment_id"),
    )
    op.create_table(
        "paper_notes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("paper_id", sa.Integer(), nullable=False),
        sa.Column("fragment_id", sa.Integer(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["fragment_id"], ["paper_fragments.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["paper_id"], ["papers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_paper_notes_user_paper", "paper_notes", ["user_id", "paper_id"])
    with op.batch_alter_table("papers") as batch:
        batch.drop_constraint("ck_papers_user_status", type_="check")
        batch.create_check_constraint("ck_papers_user_status", "user_status IN ('pending', 'pre_read', 'worth_reading', 'reading', 'value_extracted', 'not_relevant', 'archived')")


def downgrade() -> None:
    with op.batch_alter_table("papers") as batch:
        batch.drop_constraint("ck_papers_user_status", type_="check")
        batch.create_check_constraint("ck_papers_user_status", "user_status IN ('pending', 'pre_read', 'worth_reading', 'not_relevant', 'archived')")
    op.drop_index("ix_paper_notes_user_paper", table_name="paper_notes")
    op.drop_table("paper_notes")
    op.drop_table("paper_fragment_drafts")
    op.drop_index("ix_paper_fragments_paper", table_name="paper_fragments")
    op.drop_index("uq_paper_fragments_paper_source", table_name="paper_fragments")
    op.drop_table("paper_fragments")
