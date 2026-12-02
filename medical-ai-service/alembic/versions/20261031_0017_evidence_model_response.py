"""Persist model response separately from reviewed claims."""
from alembic import op
import sqlalchemy as sa

revision = "20261031_0017"
down_revision = "20261031_0016"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("evidence_runs", sa.Column("model_response", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("evidence_runs", "model_response")
