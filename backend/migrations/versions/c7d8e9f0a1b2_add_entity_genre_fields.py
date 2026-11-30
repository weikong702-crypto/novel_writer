"""add entity type / gender / genre fields

Revision ID: c7d8e9f0a1b2
Revises: a1b2c3d4e5f6
Create Date: 2026-11-29
"""
from alembic import op
import sqlalchemy as sa


revision = 'c7d8e9f0a1b2'
down_revision = 'a1b2c3d4e5f6'
branch_labels = None
depends_on = None


def _add_columns(table, columns):
    """幂等加列：MySQL 不支持给 TEXT 加默认值，文本列用 nullable 默认"""
    bind = op.get_bind()
    existing = {c['name'] for c in sa.inspect(bind).get_columns(table)}
    for column in columns:
        if column.name not in existing:
            op.add_column(table, column)


def upgrade():
    # 小说题材
    _add_columns('novels', [
        sa.Column('genre', sa.String(50), server_default=''),
        sa.Column('sub_genres', sa.Text(), nullable=True),
        sa.Column('custom_tags', sa.Text(), nullable=True),
    ])

    # 角色实体类型与性别说明
    _add_columns('characters', [
        sa.Column('entity_type', sa.String(20), server_default='human'),
        sa.Column('gender_notes', sa.Text(), nullable=True),
    ])

    # 物品器灵
    _add_columns('items', [
        sa.Column('item_type', sa.String(20), server_default='other'),
        sa.Column('has_spirit', sa.Boolean(), server_default=sa.text('0')),
        sa.Column('spirit_name', sa.String(100), server_default=''),
        sa.Column('spirit_gender', sa.String(20), server_default=''),
        sa.Column('spirit_personality', sa.Text(), nullable=True),
        sa.Column('spirit_notes', sa.Text(), nullable=True),
    ])


def downgrade():
    for table, name in [
        ('items', 'spirit_notes'), ('items', 'spirit_personality'),
        ('items', 'spirit_gender'), ('items', 'spirit_name'),
        ('items', 'has_spirit'), ('items', 'item_type'),
        ('characters', 'gender_notes'), ('characters', 'entity_type'),
        ('novels', 'custom_tags'), ('novels', 'sub_genres'), ('novels', 'genre'),
    ]:
        bind = op.get_bind()
        existing = {c['name'] for c in sa.inspect(bind).get_columns(table)}
        if name in existing:
            op.drop_column(table, name)
