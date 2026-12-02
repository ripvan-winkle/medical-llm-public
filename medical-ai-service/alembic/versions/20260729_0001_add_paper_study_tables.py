"""Add personal paper study tables.

Revision ID: 20260729_0001
Revises: 20260726_0001
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260729_0001"
down_revision: Union[str, None] = "20260726_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "papers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("storage_path", sa.String(length=512), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=True),
        sa.Column("focus_direction", sa.String(length=100), nullable=True),
        sa.Column("parse_status", sa.String(length=32), nullable=False, server_default="parsing"),
        sa.Column("pre_read_status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("user_status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("parse_status IN ('parsing', 'parsed', 'parse_failed')", name="ck_papers_parse_status"),
        sa.CheckConstraint("pre_read_status IN ('pending', 'pre_reading', 'pre_read_done', 'pre_read_failed')", name="ck_papers_pre_read_status"),
        sa.CheckConstraint("user_status IN ('pending', 'pre_read', 'worth_reading', 'not_relevant', 'archived')", name="ck_papers_user_status"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("storage_path"),
    )
    op.create_index("ix_papers_user_id", "papers", ["user_id"])
    op.create_index("ix_papers_content_sha256", "papers", ["content_sha256"])
    op.create_index("ix_papers_user_updated_at", "papers", ["user_id", "updated_at"])
    op.create_index("ix_papers_user_status", "papers", ["user_id", "user_status"])
    op.create_table(
        "paper_parses",
        sa.Column("paper_id", sa.Integer(), nullable=False),
        sa.Column("parser_name", sa.String(length=64), nullable=False),
        sa.Column("parser_version", sa.String(length=64), nullable=True),
        sa.Column("parsed_text", sa.Text(), nullable=True),
        sa.Column("sections", sa.JSON(), nullable=True),
        sa.Column("tables", sa.JSON(), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["paper_id"], ["papers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("paper_id"),
    )
    op.create_table(
        "paper_pre_reads",
        sa.Column("paper_id", sa.Integer(), nullable=False),
        sa.Column("input_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("prompt_version", sa.String(length=64), nullable=False),
        sa.Column("content", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["paper_id"], ["papers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("paper_id"),
    )


def downgrade() -> None:
    op.drop_table("paper_pre_reads")
    op.drop_table("paper_parses")
    op.drop_index("ix_papers_user_status", table_name="papers")
    op.drop_index("ix_papers_user_updated_at", table_name="papers")
    op.drop_index("ix_papers_content_sha256", table_name="papers")
    op.drop_index("ix_papers_user_id", table_name="papers")
    op.drop_table("papers")
