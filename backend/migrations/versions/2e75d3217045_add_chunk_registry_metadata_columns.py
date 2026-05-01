"""add chunk_registry metadata columns

Revision ID: 2e75d3217045
Revises: 2ded26513fae
Create Date: 2026-05-01 07:26:24.578784

"""
from alembic import op
import sqlalchemy as sa


revision = '2e75d3217045'
down_revision = '2ded26513fae'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('chunk_registry', schema=None) as batch_op:
        batch_op.add_column(sa.Column('chapter_title', sa.String(length=500), nullable=True))
        batch_op.add_column(sa.Column('document_type', sa.String(length=50), nullable=True))
        batch_op.add_column(sa.Column('key_entities', sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table('chunk_registry', schema=None) as batch_op:
        batch_op.drop_column('key_entities')
        batch_op.drop_column('document_type')
        batch_op.drop_column('chapter_title')
