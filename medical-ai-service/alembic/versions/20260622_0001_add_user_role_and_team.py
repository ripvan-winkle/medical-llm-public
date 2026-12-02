"""add user role and team

Revision ID: 20260622_0001
Revises: 20260621_0001
Create Date: 2026-06-22 00:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260622_0001"
down_revision: Union[str, None] = "20260621_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("role", sa.String(length=32), server_default="user", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("team_value", sa.String(length=64), server_default="academic_research", nullable=False),
    )
    op.create_index(op.f("ix_users_role"), "users", ["role"], unique=False)
    op.create_index(op.f("ix_users_team_value"), "users", ["team_value"], unique=False)
    op.execute("UPDATE users SET role = 'user' WHERE role IS NULL OR role = ''")
    op.execute("UPDATE users SET team_value = 'academic_research' WHERE team_value IS NULL OR team_value = ''")
    op.alter_column("users", "role", server_default=None)
    op.alter_column("users", "team_value", server_default=None)


def downgrade() -> None:
    op.drop_index(op.f("ix_users_team_value"), table_name="users")
    op.drop_index(op.f("ix_users_role"), table_name="users")
    op.drop_column("users", "team_value")
    op.drop_column("users", "role")
