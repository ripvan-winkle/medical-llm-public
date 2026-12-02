"""Associate personal notes with a method analysis.

Revision ID: 20260730_0005
Revises: 20260730_0004
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260730_0005"
down_revision: Union[str, None] = "20260730_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("paper_notes") as batch:
        batch.add_column(sa.Column("method_analysis_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_paper_notes_method_analysis", "paper_method_analyses", ["method_analysis_id"], ["id"], ondelete="SET NULL")
        batch.create_index("ix_paper_notes_method_analysis_id", ["method_analysis_id"])


def downgrade() -> None:
    with op.batch_alter_table("paper_notes") as batch:
        batch.drop_index("ix_paper_notes_method_analysis_id")
        batch.drop_constraint("fk_paper_notes_method_analysis", type_="foreignkey")
        batch.drop_column("method_analysis_id")
