"""Add independent append-only human research revisions."""

from alembic import op
import sqlalchemy as sa

revision = "20261031_0016"
down_revision = "20261031_0015"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "evidence_human_revisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("evidence_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("previous_id", sa.Integer(), sa.ForeignKey("evidence_human_revisions.id"), nullable=True),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("run_id", "revision_number", name="uq_evidence_human_revision_number"),
        sa.UniqueConstraint("run_id", "idempotency_key", name="uq_evidence_human_revision_key"),
    )
    op.create_index("ix_evidence_human_revisions_run_id", "evidence_human_revisions", ["run_id"])


def downgrade():
    op.drop_index("ix_evidence_human_revisions_run_id", table_name="evidence_human_revisions")
    op.drop_table("evidence_human_revisions")
