"""Persist operation worker identity and recoverable stream state."""
from alembic import op
import sqlalchemy as sa

revision = '20261115_0020'
down_revision = '20261115_0019'
branch_labels = None
depends_on = None


def upgrade():
    for column in [
        sa.Column('worker_node', sa.String(64), nullable=True),
        sa.Column('worker_pid', sa.Integer(), nullable=True),
        sa.Column('attempt_id', sa.String(64), nullable=True),
        sa.Column('mode', sa.String(32), nullable=True),
        sa.Column('initial_conversation_id', sa.Integer(), nullable=True),
        sa.Column('workspace_key', sa.String(128), nullable=True),
        sa.Column('requested_collection', sa.String(128), nullable=True),
        sa.Column('multi_doc_mode', sa.Boolean(), nullable=False, server_default=sa.text('0')),
        sa.Column('partial_content', sa.Text(), nullable=True),
        sa.Column('partial_metadata', sa.JSON(), nullable=True),
    ]:
        op.add_column('chat_operations', column)
    for column in [sa.Column('worker_node', sa.String(64), nullable=True),
                   sa.Column('worker_pid', sa.Integer(), nullable=True),
                   sa.Column('attempt_id', sa.String(64), nullable=True)]:
        op.add_column('document_operations', column)


def downgrade():
    for name in ('attempt_id', 'worker_pid', 'worker_node'):
        op.drop_column('document_operations', name)
    for name in ('partial_metadata', 'partial_content', 'multi_doc_mode', 'requested_collection',
                 'workspace_key', 'initial_conversation_id', 'mode', 'attempt_id', 'worker_pid', 'worker_node'):
        op.drop_column('chat_operations', name)
