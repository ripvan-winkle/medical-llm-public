"""Retain retired workspace identities for historical receipts."""

import sqlalchemy as sa
from alembic import op

revision = "20261124_0034"
down_revision = "20261123_0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("research_workspaces", sa.Column("deleted_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    raise RuntimeError("Workspace retirement history requires an explicit rollback plan")
