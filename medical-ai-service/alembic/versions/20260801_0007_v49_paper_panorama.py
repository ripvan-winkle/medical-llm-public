"""Add versioned paper panorama data.

Revision ID: 20260801_0007
Revises: 20260730_0006
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260801_0007"
down_revision: Union[str, None] = "20260730_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("paper_pre_reads", sa.Column("panorama", sa.JSON(), nullable=True))
    op.add_column(
        "paper_pre_reads",
        sa.Column("analysis_version", sa.Integer(), nullable=False, server_default="1"),
    )


def downgrade() -> None:
    op.drop_column("paper_pre_reads", "analysis_version")
    op.drop_column("paper_pre_reads", "panorama")
