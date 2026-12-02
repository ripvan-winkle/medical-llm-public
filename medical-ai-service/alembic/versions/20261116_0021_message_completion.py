"""Record trusted assistant completion and operation linkage."""
from alembic import op
import sqlalchemy as sa

revision = '20261116_0021'
down_revision = '20261115_0020'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('messages', sa.Column('generation_completed', sa.Boolean(), nullable=False, server_default=sa.text('0')))
    op.add_column('chat_operations', sa.Column('assistant_message_id', sa.Integer(), nullable=True))
    op.create_unique_constraint('uq_chat_operations_assistant_message_id', 'chat_operations', ['assistant_message_id'])
    op.create_foreign_key('fk_chat_operations_assistant_message_id', 'chat_operations', 'messages', ['assistant_message_id'], ['id'], ondelete='SET NULL')


def downgrade():
    op.drop_constraint('fk_chat_operations_assistant_message_id', 'chat_operations', type_='foreignkey')
    op.drop_constraint('uq_chat_operations_assistant_message_id', 'chat_operations', type_='unique')
    op.drop_column('chat_operations', 'assistant_message_id')
    op.drop_column('messages', 'generation_completed')
