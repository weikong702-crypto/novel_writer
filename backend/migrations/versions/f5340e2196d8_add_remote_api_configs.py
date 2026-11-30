"""add remote_api_configs

Revision ID: f5340e2196d8
Revises: b6c07d73b512
Create Date: 2026-11-28 05:43:46.768668

"""
from alembic import op
import sqlalchemy as sa


revision = 'f5340e2196d8'
down_revision = 'b6c07d73b512'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('remote_api_configs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('api_base', sa.String(length=500), nullable=False),
    sa.Column('api_key', sa.String(length=500), nullable=False),
    sa.Column('model', sa.String(length=100), nullable=False),
    sa.Column('provider', sa.String(length=50), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=True),
    sa.Column('max_tokens', sa.Integer(), nullable=True),
    sa.Column('temperature', sa.Float(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )


def downgrade():
    op.drop_table('remote_api_configs')