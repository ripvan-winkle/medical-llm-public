"""Persist guest identities and audited feature settings."""
from alembic import op
import sqlalchemy as sa

revision = "20260909_0012"
down_revision = "20260809_0011"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("is_guest", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("guest_expires_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("guest_generations", sa.Integer(), nullable=False, server_default="0"))
    op.create_table("feature_settings", sa.Column("key", sa.String(64), primary_key=True), sa.Column("enabled", sa.Boolean(), nullable=False), sa.Column("updated_at", sa.DateTime(), nullable=False), sa.Column("updated_by", sa.Integer(), nullable=True))
    op.create_table("feature_setting_audits", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("key", sa.String(64), nullable=False), sa.Column("enabled", sa.Boolean(), nullable=False), sa.Column("actor_id", sa.Integer(), nullable=False), sa.Column("occurred_at", sa.DateTime(), nullable=False), sa.Column("result", sa.String(32), nullable=False))
    op.create_table("guest_generation_leases", sa.Column("token", sa.String(64), primary_key=True), sa.Column("user_id", sa.Integer(), nullable=False, index=True), sa.Column("expires_at", sa.DateTime(), nullable=False))
    op.execute(sa.text("INSERT INTO feature_settings (`key`, enabled, updated_at) VALUES ('guest_access', false, CURRENT_TIMESTAMP)"))


def downgrade():
    op.drop_table("guest_generation_leases")
    op.drop_table("feature_setting_audits")
    op.drop_table("feature_settings")
    for column in ("guest_generations", "guest_expires_at", "is_guest"):
        op.drop_column("users", column)
