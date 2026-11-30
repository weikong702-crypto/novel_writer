"""add short story mode

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa


revision = 'f2a3b4c5d6e7'
down_revision = 'e1f2a3b4c5d6'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    existing = {c['name'] for c in sa.inspect(bind).get_columns('novels')}
    if 'writing_mode' not in existing:
        op.add_column('novels', sa.Column(
            'writing_mode', sa.String(length=16), nullable=False, server_default='long'))
    if 'target_words' not in existing:
        op.add_column('novels', sa.Column('target_words', sa.Integer(), nullable=True))


def downgrade():
    bind = op.get_bind()
    existing = {c['name'] for c in sa.inspect(bind).get_columns('novels')}
    if 'target_words' in existing:
        op.drop_column('novels', 'target_words')
    if 'writing_mode' in existing:
        op.drop_column('novels', 'writing_mode')
