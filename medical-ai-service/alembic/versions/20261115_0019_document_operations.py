"""Persist document upload operation identity."""
from alembic import op
import sqlalchemy as sa

revision = '20261115_0019'
down_revision = '20261115_0018'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('document_operations',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('operation_id', sa.String(64), nullable=False),
        sa.Column('fingerprint', sa.String(64), nullable=False),
        sa.Column('document_id', sa.Integer(), sa.ForeignKey('documents.id', ondelete='SET NULL'), nullable=True),
        sa.Column('state', sa.String(20), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('user_id', 'operation_id', name='uq_document_operation_user_key'))
    op.create_index('ix_document_operations_user_id', 'document_operations', ['user_id'])


def downgrade():
    op.drop_index('ix_document_operations_user_id', table_name='document_operations')
    op.drop_table('document_operations')
