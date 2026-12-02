"""Expand parsed paper text storage.

Revision ID: 20260729_0002
Revises: 20260729_0001
"""

from typing import Sequence, Union

from alembic import op
from sqlalchemy.dialects import mysql


revision: str = "20260729_0002"
down_revision: Union[str, None] = "20260729_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("paper_parses", "parsed_text", existing_type=mysql.TEXT(), type_=mysql.MEDIUMTEXT(), existing_nullable=True)


def downgrade() -> None:
    op.alter_column("paper_parses", "parsed_text", existing_type=mysql.MEDIUMTEXT(), type_=mysql.TEXT(), existing_nullable=True)
