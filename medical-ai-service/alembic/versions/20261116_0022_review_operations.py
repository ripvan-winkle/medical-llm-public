"""Persist review operations and evidence mutation barriers."""
from alembic import op
import sqlalchemy as sa

revision = '20261116_0022'
down_revision = '20261116_0021'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('documents', sa.Column('evidence_mutating', sa.Boolean(), nullable=False, server_default=sa.text('0')))
    op.create_table('review_operations',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('conversation_id', sa.Integer(), sa.ForeignKey('conversations.id', ondelete='CASCADE'), nullable=False),
        sa.Column('message_id', sa.Integer(), sa.ForeignKey('messages.id', ondelete='CASCADE'), nullable=False),
        sa.Column('operation_id', sa.String(64), nullable=False),
        sa.Column('fingerprint', sa.String(64), nullable=False),
        sa.Column('answer_version', sa.String(64), nullable=False),
        sa.Column('snapshot_id', sa.String(64), nullable=False),
        sa.Column('state', sa.String(20), nullable=False),
        sa.Column('attempt_id', sa.String(64), nullable=False),
        sa.Column('upstream_unknown', sa.Boolean(), nullable=False, server_default=sa.text('1')),
        sa.Column('result', sa.JSON(), nullable=True),
        sa.Column('error_code', sa.String(64), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('user_id', 'operation_id', name='uq_review_user_operation'))
    for name in ('user_id', 'conversation_id', 'message_id'):
        op.create_index('ix_review_operations_' + name, 'review_operations', [name])


def downgrade():
    op.drop_table('review_operations')
    op.drop_column('documents', 'evidence_mutating')
