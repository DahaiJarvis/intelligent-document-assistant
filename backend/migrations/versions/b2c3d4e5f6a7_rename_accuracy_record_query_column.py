"""rename accuracy_records.query to user_query

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-05-22 12:00:00.000000

"""
from alembic import op


revision = 'b2c3d4e5f6a7'
down_revision = 'a1b2c3d4e5f6'
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column('accuracy_records', 'query', new_column_name='user_query')


def downgrade():
    op.alter_column('accuracy_records', 'user_query', new_column_name='query')
