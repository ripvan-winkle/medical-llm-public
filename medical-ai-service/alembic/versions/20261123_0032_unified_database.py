"""Join the research draft and Vision knowledge migration heads."""

revision = "20261123_0032"
down_revision = ("20261119_0027", "20261121_0031")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    raise RuntimeError("Splitting the unified database requires an explicit recovery plan")
