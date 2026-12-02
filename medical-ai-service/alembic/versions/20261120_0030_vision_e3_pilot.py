"""Persist Vision pilot turn boundaries independently of native chat history."""
import sqlalchemy as sa
from alembic import op

revision = '20261120_0030'
down_revision = '20261117_0025'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'vision_pilot_turns',
        sa.Column('operation_id', sa.String(36), primary_key=True),
        sa.Column('actor', sa.String(36), nullable=False),
        sa.Column('run_id', sa.String(36), nullable=False),
        sa.Column('workspace_id', sa.Integer, nullable=False),
        sa.Column('payload', sa.JSON, nullable=False),
        sa.Column('body_sha256', sa.String(64), nullable=False),
        sa.Column('vision_body_sha256', sa.String(64), nullable=False),
        sa.Column('native_operation_id', sa.Integer, unique=True),
        sa.Column('local_error', sa.String(40)),
    )


def downgrade():
    raise RuntimeError('Vision pilot downgrade requires an explicit recovery plan')
