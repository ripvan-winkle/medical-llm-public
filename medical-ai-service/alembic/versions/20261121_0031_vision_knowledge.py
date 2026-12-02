"""Persist durable Vision knowledge request and retrieval receipts."""
import sqlalchemy as sa
from alembic import op

revision = "20261121_0031"
down_revision = "20261120_0030"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "vision_knowledge_turns",
        sa.Column("operation_id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.Integer(), nullable=False),
        sa.Column("identity_sha256", sa.String(64), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("request_payload", sa.JSON(), nullable=False),
        sa.Column("workspace_revision", sa.Integer(), nullable=False),
        sa.Column("owner_revision", sa.Integer(), nullable=False),
        sa.Column("native_operation_id", sa.Integer(), unique=True),
        sa.Column("retrieval_run_id", sa.String(36)),
        sa.Column("retrieval_source", sa.String(24)),
        sa.Column("retrieval_status", sa.String(12)),
        sa.Column("provider_admissions", sa.Integer(), nullable=False),
        sa.Column("local_error", sa.String(40)),
    )


def downgrade():
    raise RuntimeError("Vision knowledge downgrade requires an explicit recovery plan")
