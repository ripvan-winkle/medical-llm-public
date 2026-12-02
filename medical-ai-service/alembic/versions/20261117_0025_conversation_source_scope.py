"""Persist explicit source selection for a conversation."""

import sqlalchemy as sa
from alembic import op

revision = "20261117_0025"
down_revision = "20261116_0024"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "mysql":
        raise RuntimeError("source scope migration requires MySQL")
    columns = {item["name"] for item in sa.inspect(bind).get_columns("conversations")}
    if "source_scope" in columns or "source_scope_revision" in columns:
        raise RuntimeError("source scope columns already exist; reconcile before migration")
    op.add_column("conversations", sa.Column("source_scope", sa.JSON(), nullable=True))
    op.add_column("conversations", sa.Column("source_scope_revision", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    raise RuntimeError("source scope downgrade requires an explicit recovery plan")
