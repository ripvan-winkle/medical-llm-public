"""Scope workspace key uniqueness to its owner."""

from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect


revision: str = "20260721_0001"
down_revision: Union[str, None] = "20260720_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _index_exists(table_name: str, index_name: str) -> bool:
    inspector = inspect(op.get_bind())
    indexes = inspector.get_indexes(table_name)
    constraints = inspector.get_unique_constraints(table_name)
    return any(item["name"] == index_name for item in indexes + constraints)


def upgrade() -> None:
    if _index_exists("research_workspaces", "uq_research_workspaces_key"):
        op.drop_constraint("uq_research_workspaces_key", "research_workspaces", type_="unique")
    if not _index_exists("research_workspaces", "uq_research_workspaces_owner_key"):
        op.create_unique_constraint("uq_research_workspaces_owner_key", "research_workspaces", ["owner_user_id", "key"])


def downgrade() -> None:
    if _index_exists("research_workspaces", "uq_research_workspaces_owner_key"):
        op.drop_constraint("uq_research_workspaces_owner_key", "research_workspaces", type_="unique")
    if not _index_exists("research_workspaces", "uq_research_workspaces_key"):
        op.create_unique_constraint("uq_research_workspaces_key", "research_workspaces", ["key"])
