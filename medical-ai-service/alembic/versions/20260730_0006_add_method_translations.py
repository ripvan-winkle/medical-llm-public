"""Add versioned method translations.

Revision ID: 20260730_0006
Revises: 20260730_0005
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260730_0006"
down_revision: Union[str, None] = "20260730_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "paper_method_translations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("paper_id", sa.Integer(), nullable=False),
        sa.Column("method_analysis_id", sa.Integer(), nullable=False),
        sa.Column("source_kind", sa.String(length=24), nullable=False),
        sa.Column("source_key", sa.String(length=128), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("translated_text", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'running', 'succeeded', 'failed', 'timed_out')", name="ck_paper_method_translation_status"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["paper_id"], ["papers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["method_analysis_id"], ["paper_method_analyses.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "paper_id", "method_analysis_id", "source_kind", "source_key", name="uq_paper_method_translation_source"),
    )
    op.create_index("ix_paper_method_translations_user_id", "paper_method_translations", ["user_id"])
    op.create_index("ix_paper_method_translations_paper_id", "paper_method_translations", ["paper_id"])
    op.create_index("ix_paper_method_translations_method_analysis_id", "paper_method_translations", ["method_analysis_id"])


def downgrade() -> None:
    op.drop_index("ix_paper_method_translations_method_analysis_id", table_name="paper_method_translations")
    op.drop_index("ix_paper_method_translations_paper_id", table_name="paper_method_translations")
    op.drop_index("ix_paper_method_translations_user_id", table_name="paper_method_translations")
    op.drop_table("paper_method_translations")
