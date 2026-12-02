"""Add owner-scoped V5.2 Evidence Run storage."""
from alembic import op
import sqlalchemy as sa

revision = "20261004_0013"
down_revision = "20260909_0012"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "evidence_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.String(36), nullable=False, unique=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("runner", sa.String(16), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("workspace_key", sa.String(128), nullable=True),
        sa.Column("collection", sa.String(128), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("claims", sa.JSON(), nullable=False),
        sa.Column("gaps", sa.JSON(), nullable=False),
        sa.Column("review", sa.JSON(), nullable=False),
        sa.Column("trace", sa.JSON(), nullable=False),
        sa.Column("checkpoint", sa.JSON(), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(), nullable=True),
        sa.Column("error_category", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_evidence_runs_owner_idempotency"),
    )
    op.create_index("ix_evidence_runs_user_id", "evidence_runs", ["user_id"])
    op.create_index("ix_evidence_runs_status", "evidence_runs", ["status"])
    op.create_index("ix_evidence_runs_owner_status", "evidence_runs", ["user_id", "status"])


def downgrade():
    op.drop_index("ix_evidence_runs_owner_status", table_name="evidence_runs")
    op.drop_index("ix_evidence_runs_status", table_name="evidence_runs")
    op.drop_index("ix_evidence_runs_user_id", table_name="evidence_runs")
    op.drop_table("evidence_runs")
