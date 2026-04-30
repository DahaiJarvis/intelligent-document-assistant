"""add feedback columns and department fk

Revision ID: 2ded26513fae
Revises: 
Create Date: 2026-05-01 01:21:10.399013

"""
from alembic import op
import sqlalchemy as sa


revision = '2ded26513fae'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('knowledge_bases', schema=None) as batch_op:
        batch_op.create_foreign_key(None, 'departments', ['department_id'], ['id'])

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column('email',
               existing_type=sa.VARCHAR(length=120),
               nullable=True)
        batch_op.create_index(batch_op.f('ix_users_platform_uid'), ['platform_uid'], unique=True)


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_users_platform_uid'))
        batch_op.alter_column('email',
               existing_type=sa.VARCHAR(length=120),
               nullable=False)

    with op.batch_alter_table('knowledge_bases', schema=None) as batch_op:
        batch_op.drop_constraint(None, type_='foreignkey')
