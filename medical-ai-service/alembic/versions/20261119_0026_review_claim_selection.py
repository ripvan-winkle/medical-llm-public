"""Bind a review operation to the user's explicit choice of claims."""

import sqlalchemy as sa
from alembic import op

revision = "20261119_0026"
down_revision = "20261117_0025"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("review_operations", sa.Column("selected_claim_ids", sa.JSON(), nullable=True))
    op.add_column(
        "review_operations",
        sa.Column("execution_claimed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade():
    raise RuntimeError("review claim selection downgrade requires an explicit recovery plan")
