"""Version paper follow-up decisions.

Revision ID: 20260809_0011
Revises: 20260802_0010
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260809_0011"
down_revision: Union[str, None] = "20260802_0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("paper_follow_ups", sa.Column("contract_version", sa.String(length=16), nullable=True))
    op.add_column("paper_follow_ups", sa.Column("reason_code", sa.String(length=64), nullable=True))
    op.add_column("paper_follow_ups", sa.Column("scope", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("paper_follow_ups", "scope")
    op.drop_column("paper_follow_ups", "reason_code")
    op.drop_column("paper_follow_ups", "contract_version")
