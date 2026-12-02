"""Add the documents list ordering index."""

from typing import Sequence, Union

from alembic import op


revision: str = "20260719_0001"
down_revision: Union[str, None] = "20260713_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_documents_created_at_id", "documents", ["created_at", "id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_documents_created_at_id", table_name="documents")
