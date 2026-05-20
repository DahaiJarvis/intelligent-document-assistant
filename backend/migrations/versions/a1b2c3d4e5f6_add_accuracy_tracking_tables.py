"""add accuracy tracking tables

Revision ID: a1b2c3d4e5f6
Revises: 064503509361
Create Date: 2026-05-20 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'a1b2c3d4e5f6'
down_revision = '064503509361'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'accuracy_records',
        sa.Column('id', sa.String(length=36), primary_key=True),
        sa.Column('message_id', sa.String(length=36), sa.ForeignKey('chat_messages.id'), nullable=False, index=True),
        sa.Column('session_id', sa.String(length=36), sa.ForeignKey('chat_sessions.id'), nullable=False, index=True),
        sa.Column('kb_id', sa.String(length=36), default='', index=True),
        sa.Column('query', sa.Text, default=''),
        sa.Column('answer', sa.Text, default=''),
        sa.Column('faithfulness', sa.Float, default=0.0),
        sa.Column('hallucination_rate', sa.Float, default=0.0),
        sa.Column('total_claims', sa.Integer, default=0),
        sa.Column('supported_count', sa.Integer, default=0),
        sa.Column('unsupported_count', sa.Integer, default=0),
        sa.Column('uncertain_count', sa.Integer, default=0),
        sa.Column('action', sa.String(length=30), default=''),
        sa.Column('claims_detail', sa.Text, default='[]'),
        sa.Column('unsupported_claims', sa.Text, default='[]'),
        sa.Column('created_at', sa.DateTime, server_default=sa.func.now()),
    )

    op.create_table(
        'accuracy_daily_stats',
        sa.Column('id', sa.String(length=36), primary_key=True),
        sa.Column('stat_date', sa.Date, nullable=False, unique=True, index=True),
        sa.Column('kb_id', sa.String(length=36), default='', index=True),
        sa.Column('total_verified', sa.Integer, default=0),
        sa.Column('total_claims', sa.Integer, default=0),
        sa.Column('total_supported', sa.Integer, default=0),
        sa.Column('total_unsupported', sa.Integer, default=0),
        sa.Column('high_faithfulness_count', sa.Integer, default=0),
        sa.Column('medium_faithfulness_count', sa.Integer, default=0),
        sa.Column('low_faithfulness_count', sa.Integer, default=0),
        sa.Column('high_hallucination_count', sa.Integer, default=0),
        sa.Column('avg_faithfulness', sa.Float, default=0.0),
        sa.Column('avg_hallucination_rate', sa.Float, default=0.0),
        sa.Column('regenerate_count', sa.Integer, default=0),
        sa.Column('blocked_count', sa.Integer, default=0),
        sa.Column('flagged_count', sa.Integer, default=0),
        sa.Column('hallucination_patterns_json', sa.Text, default='{}'),
        sa.Column('created_at', sa.DateTime, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
    )


def downgrade():
    op.drop_table('accuracy_daily_stats')
    op.drop_table('accuracy_records')
