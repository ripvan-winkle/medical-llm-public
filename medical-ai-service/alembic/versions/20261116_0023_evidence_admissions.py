"""Persist evidence admissions shared by model calls and document mutations."""
from alembic import op
import sqlalchemy as sa

revision = '20261116_0023'
down_revision = '20261116_0022'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('evidence_admissions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('document_id', sa.Integer(), sa.ForeignKey('documents.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('collection', sa.String(128), nullable=False),
        sa.Column('call_id', sa.String(64), nullable=False),
        sa.Column('attempt_id', sa.String(64), nullable=False),
        sa.Column('worker_id', sa.String(128), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('attempt_id', 'document_id', name='uq_evidence_admission_attempt_document'))
    op.create_index('ix_evidence_admissions_document_id', 'evidence_admissions', ['document_id'])
    op.create_index('ix_evidence_admissions_attempt_id', 'evidence_admissions', ['attempt_id'])


def downgrade():
    op.drop_table('evidence_admissions')
