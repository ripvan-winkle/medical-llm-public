"""Preserve feedback when its chat records are deleted.

Revision ID: 20260726_0001
Revises: 20260721_0001
Create Date: 2026-07-26 00:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260726_0001"
down_revision: Union[str, None] = "20260721_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_FOREIGN_KEYS = (
    ("conversation_id", "conversations"),
    ("message_id", "messages"),
)


def _replace_foreign_key(column: str, target_table: str, *, ondelete: str | None) -> None:
    table_name = "message_feedbacks"
    foreign_keys = sa.inspect(op.get_bind()).get_foreign_keys(table_name)
    foreign_key = next(
        (
            item
            for item in foreign_keys
            if item["constrained_columns"] == [column] and item["referred_table"] == target_table
        ),
        None,
    )
    if foreign_key is None or not foreign_key["name"]:
        raise RuntimeError(f"Cannot find {table_name}.{column} foreign key for migration")
    op.drop_constraint(foreign_key["name"], table_name, type_="foreignkey")
    op.create_foreign_key(
        f"fk_{table_name}_{column}_{target_table}",
        table_name,
        target_table,
        [column],
        ["id"],
        ondelete=ondelete,
    )


def upgrade() -> None:
    for column, target_table in _FOREIGN_KEYS:
        _replace_foreign_key(column, target_table, ondelete="SET NULL")


def downgrade() -> None:
    for column, target_table in _FOREIGN_KEYS:
        _replace_foreign_key(column, target_table, ondelete=None)
