"""Retire the dedicated paper-study tables after verified backup."""
from alembic import op

revision = '20261030_0014'
down_revision = '20261004_0013'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_table('paper_notes')
    op.drop_table('paper_method_translations')
    op.drop_table('paper_fragment_drafts')
    op.drop_table('paper_follow_ups')
    op.drop_table('paper_reading_memories')
    op.drop_table('paper_pre_reads')
    op.drop_table('paper_parses')
    op.drop_table('paper_method_analyses')
    op.drop_table('paper_fragments')
    op.drop_table('papers')


def downgrade():
    raise RuntimeError('Paper data requires a verified external backup and an independent restoration procedure')
