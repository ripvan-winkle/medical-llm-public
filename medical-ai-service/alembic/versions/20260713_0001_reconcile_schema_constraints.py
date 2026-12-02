"""Reconcile constraints that predate the Alembic-only schema contract."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260713_0001"
down_revision: Union[str, None] = "20260704_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


CONSTRAINTS = (
    ("documents", "ck_documents_visibility", "visibility IN ('private', 'team')"),
    (
        "documents",
        "ck_documents_team_value",
        "team_value IN ('medical_affairs', 'academic_research')",
    ),
    ("users", "ck_users_role", "role IN ('user', 'admin', 'super_admin')"),
    (
        "users",
        "ck_users_team_value",
        "team_value IN ('medical_affairs', 'academic_research')",
    ),
)


def _reject_invalid_existing_data() -> None:
    checks = (
        ("documents", "visibility NOT IN ('private', 'team') OR visibility IS NULL"),
        (
            "documents",
            "team_value NOT IN ('medical_affairs', 'academic_research') OR team_value IS NULL",
        ),
        ("users", "role NOT IN ('user', 'admin', 'super_admin') OR role IS NULL"),
        (
            "users",
            "team_value NOT IN ('medical_affairs', 'academic_research') OR team_value IS NULL",
        ),
    )
    bind = op.get_bind()
    for table, predicate in checks:
        count = bind.execute(sa.text(f"SELECT COUNT(*) FROM {table} WHERE {predicate}")).scalar_one()
        if count:
            raise RuntimeError(
                f"Cannot add V3.11 constraints: {table} contains {count} invalid rows. "
                "Repair data explicitly before retrying this migration."
            )


def upgrade() -> None:
    _reject_invalid_existing_data()
    for table, name, expression in CONSTRAINTS:
        op.create_check_constraint(name, table, expression)


def downgrade() -> None:
    for table, name, _ in reversed(CONSTRAINTS):
        op.drop_constraint(name, table, type_="check")
