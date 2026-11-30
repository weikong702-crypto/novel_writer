"""add protagonist / key characters fields

Revision ID: d8e9f0a1b2c3
Revises: c7d8e9f0a1b2
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa


revision = 'd8e9f0a1b2c3'
down_revision = 'c7d8e9f0a1b2'
branch_labels = None
depends_on = None


def _add_columns(table, columns):
    """幂等加列：MySQL 不允许 TEXT 列带默认值"""
    bind = op.get_bind()
    existing = {c['name'] for c in sa.inspect(bind).get_columns(table)}
    for column in columns:
        if column.name not in existing:
            op.add_column(table, column)


def upgrade():
    _add_columns('novels', [
        sa.Column('protagonist_setting', sa.Text(), nullable=True),
        sa.Column('key_characters', sa.Text(), nullable=True),
    ])


def downgrade():
    bind = op.get_bind()
    existing = {c['name'] for c in sa.inspect(bind).get_columns('novels')}
    for name in ('key_characters', 'protagonist_setting'):
        if name in existing:
            op.drop_column('novels', name)
