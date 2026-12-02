"""Add research workspaces and optional conversation bindings."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20260720_0001"
down_revision: Union[str, None] = "20260719_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table("research_workspaces",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("collection", sa.String(length=128), nullable=True),
        sa.Column("is_sample", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("owner_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.CheckConstraint("status IN ('active', 'archived')", name="ck_research_workspaces_status"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_user_id", "key", name="uq_research_workspaces_owner_key"),
    )
    op.create_index("ix_research_workspaces_collection", "research_workspaces", ["collection"])
    op.create_index("ix_research_workspaces_is_sample", "research_workspaces", ["is_sample"])
    op.create_index("ix_research_workspaces_owner_user_id", "research_workspaces", ["owner_user_id"])
    op.create_index("ix_research_workspaces_status", "research_workspaces", ["status"])
    op.add_column("conversations", sa.Column("workspace_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_conversations_workspace_id_research_workspaces",
        "conversations",
        "research_workspaces",
        ["workspace_id"],
        ["id"],
    )
    op.create_index("ix_conversations_workspace_id", "conversations", ["workspace_id"])
    op.execute(
        sa.text(
            """
            INSERT INTO research_workspaces (`key`, display_name, collection, is_sample, status)
            SELECT 'aidd-sample', 'AI 辅助药物靶点发现示例课题', 'aidd_v313_20260717', 1, 'active'
            WHERE NOT EXISTS (
                SELECT 1 FROM research_workspaces WHERE `key` = 'aidd-sample'
            )
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_conversations_workspace_id", table_name="conversations")
    op.drop_constraint("fk_conversations_workspace_id_research_workspaces", "conversations", type_="foreignkey")
    op.drop_column("conversations", "workspace_id")
    op.drop_index("ix_research_workspaces_status", table_name="research_workspaces")
    op.drop_index("ix_research_workspaces_owner_user_id", table_name="research_workspaces")
    op.drop_index("ix_research_workspaces_is_sample", table_name="research_workspaces")
    op.drop_index("ix_research_workspaces_collection", table_name="research_workspaces")
    op.drop_table("research_workspaces")
