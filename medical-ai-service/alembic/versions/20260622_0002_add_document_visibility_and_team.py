"""add document visibility and team

Revision ID: 20260622_0002
Revises: 20260622_0001
Create Date: 2026-06-22 00:00:01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260622_0002"
down_revision: Union[str, None] = "20260622_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("owner_user_id", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "documents",
        sa.Column("visibility", sa.String(length=16), server_default="private", nullable=False),
    )
    op.add_column(
        "documents",
        sa.Column("team_value", sa.String(length=64), server_default="academic_research", nullable=False),
    )
    op.execute("UPDATE documents SET owner_user_id = user_id WHERE owner_user_id = 0")
    op.execute("UPDATE documents SET visibility = 'private' WHERE visibility IS NULL OR visibility = ''")
    op.execute(
        "UPDATE documents "
        "SET team_value = (SELECT users.team_value FROM users WHERE users.id = documents.user_id) "
        "WHERE user_id IN (SELECT id FROM users)"
    )
    op.create_index(op.f("ix_documents_owner_user_id"), "documents", ["owner_user_id"], unique=False)
    op.create_index(op.f("ix_documents_visibility"), "documents", ["visibility"], unique=False)
    op.create_index(op.f("ix_documents_team_value"), "documents", ["team_value"], unique=False)
    op.create_foreign_key(
        op.f("fk_documents_owner_user_id_users"),
        "documents",
        "users",
        ["owner_user_id"],
        ["id"],
    )
    op.alter_column("documents", "owner_user_id", server_default=None)
    op.alter_column("documents", "visibility", server_default=None)
    op.alter_column("documents", "team_value", server_default=None)


def downgrade() -> None:
    op.drop_constraint(op.f("fk_documents_owner_user_id_users"), "documents", type_="foreignkey")
    op.drop_index(op.f("ix_documents_team_value"), table_name="documents")
    op.drop_index(op.f("ix_documents_visibility"), table_name="documents")
    op.drop_index(op.f("ix_documents_owner_user_id"), table_name="documents")
    op.drop_column("documents", "team_value")
    op.drop_column("documents", "visibility")
    op.drop_column("documents", "owner_user_id")
