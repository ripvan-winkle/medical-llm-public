"""Add versioned method profile snapshots.

Revision ID: 20260802_0008
Revises: 20260801_0007
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260802_0008"
down_revision: Union[str, None] = "20260801_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("papers", sa.Column("method_profile_override", sa.String(length=64), nullable=True))
    op.add_column("papers", sa.Column("method_profile_override_reason", sa.String(length=255), nullable=True))
    op.add_column("paper_method_analyses", sa.Column("profile_id", sa.String(length=64), nullable=True))
    op.add_column("paper_method_analyses", sa.Column("template_version", sa.String(length=64), nullable=True))
    op.add_column("paper_method_analyses", sa.Column("classification_source", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("paper_method_analyses", "classification_source")
    op.drop_column("paper_method_analyses", "template_version")
    op.drop_column("paper_method_analyses", "profile_id")
    op.drop_column("papers", "method_profile_override_reason")
    op.drop_column("papers", "method_profile_override")
