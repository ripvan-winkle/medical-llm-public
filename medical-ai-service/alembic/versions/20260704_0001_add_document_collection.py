"""Add optional document collection."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20260704_0001"
down_revision: Union[str, None] = "20260627_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("collection", sa.String(length=128), nullable=True),
    )
    op.create_index(
        op.f("ix_documents_collection"),
        "documents",
        ["collection"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_documents_collection"), table_name="documents")
    op.drop_column("documents", "collection")
