"""add volume planning fields

Revision ID: e1f2a3b4c5d6
Revises: d8e9f0a1b2c3
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa


revision = 'e1f2a3b4c5d6'
down_revision = 'd8e9f0a1b2c3'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    existing = {c['name'] for c in sa.inspect(bind).get_columns('volumes')}
    if 'planned_chapters' not in existing:
        op.add_column('volumes', sa.Column('planned_chapters', sa.Integer(), nullable=True))
    if 'outline_data' not in existing:
        op.add_column('volumes', sa.Column('outline_data', sa.Text(), nullable=True))


def downgrade():
    bind = op.get_bind()
    existing = {c['name'] for c in sa.inspect(bind).get_columns('volumes')}
    if 'outline_data' in existing:
        op.drop_column('volumes', 'outline_data')
    if 'planned_chapters' in existing:
        op.drop_column('volumes', 'planned_chapters')
