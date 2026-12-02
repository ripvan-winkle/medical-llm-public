"""Persist member answer preference and teaching release identity."""
from alembic import op
import sqlalchemy as sa

revision = "20261124_0035"
down_revision = "20261124_0034"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("conversations", sa.Column("answer_mode", sa.String(16), nullable=True))
    op.create_table(
        "academic_teaching_releases",
        sa.Column("label", sa.String(16), primary_key=True),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("document_id", sa.Integer(), sa.ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, unique=True),
    )


def downgrade():
    op.drop_table("academic_teaching_releases")
    op.drop_column("conversations", "answer_mode")
