"""Persist explicit research document scope."""

from alembic import op
import sqlalchemy as sa

revision = "20261031_0015"
down_revision = "20261030_0014"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("evidence_runs", sa.Column("document_ids", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("evidence_runs", "document_ids")
