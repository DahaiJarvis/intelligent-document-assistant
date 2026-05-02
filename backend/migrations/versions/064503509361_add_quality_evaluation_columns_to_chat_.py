"""add_quality_evaluation_columns_to_chat_messages

Revision ID: 064503509361
Revises: 2e75d3217045
Create Date: 2026-05-01 23:16:28.458351

"""
from alembic import op
import sqlalchemy as sa


revision = '064503509361'
down_revision = '2e75d3217045'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('chat_messages', schema=None) as batch_op:
        batch_op.add_column(sa.Column('feedback_reason', sa.String(length=50), nullable=True))
        batch_op.add_column(sa.Column('feedback_detail', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('conversation_rating', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('quality_score', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('quality_level', sa.String(length=2), nullable=True))
        batch_op.add_column(sa.Column('quality_details', sa.Text(), nullable=True))

    op.create_table(
        'quality_evaluations',
        sa.Column('id', sa.String(length=36), primary_key=True),
        sa.Column('message_id', sa.String(length=36), sa.ForeignKey('chat_messages.id'), nullable=False, index=True),
        sa.Column('session_id', sa.String(length=36), sa.ForeignKey('chat_sessions.id'), nullable=False, index=True),
        sa.Column('overall_score', sa.Float(), default=0),
        sa.Column('quality_level', sa.String(length=2), default='C'),
        sa.Column('accuracy_score', sa.Float(), default=0),
        sa.Column('relevance_score', sa.Float(), default=0),
        sa.Column('completeness_score', sa.Float(), default=0),
        sa.Column('clarity_score', sa.Float(), default=0),
        sa.Column('safety_score', sa.Float(), default=0),
        sa.Column('faithfulness', sa.Float(), default=0),
        sa.Column('hallucination_rate', sa.Float(), default=0),
        sa.Column('answer_relevance', sa.Float(), default=0),
        sa.Column('intent_match', sa.Boolean(), default=False),
        sa.Column('information_coverage', sa.Float(), default=0),
        sa.Column('answer_completeness', sa.Float(), default=0),
        sa.Column('keyword_check_passed', sa.Boolean(), default=True),
        sa.Column('keyword_flags', sa.Text(), default='[]'),
        sa.Column('sensitive_check_passed', sa.Boolean(), default=True),
        sa.Column('sensitive_categories', sa.Text(), default='[]'),
        sa.Column('semantic_similarity_aq', sa.Float(), default=0),
        sa.Column('semantic_similarity_ac', sa.Float(), default=0),
        sa.Column('semantic_similarity_cq', sa.Float(), default=0),
        sa.Column('eval_method', sa.String(length=20), default='auto'),
        sa.Column('action_taken', sa.String(length=20), default='normal'),
        sa.Column('eval_duration_ms', sa.Float(), default=0),
        sa.Column('created_at', sa.DateTime(), nullable=True),
    )

    op.create_table(
        'quality_reviews',
        sa.Column('id', sa.String(length=36), primary_key=True),
        sa.Column('evaluation_id', sa.String(length=36), sa.ForeignKey('quality_evaluations.id'), nullable=False, index=True),
        sa.Column('message_id', sa.String(length=36), sa.ForeignKey('chat_messages.id'), nullable=False, index=True),
        sa.Column('reviewer_id', sa.String(length=36), nullable=False, index=True),
        sa.Column('accuracy_score', sa.Integer(), default=3),
        sa.Column('relevance_score', sa.Integer(), default=3),
        sa.Column('completeness_score', sa.Integer(), default=3),
        sa.Column('clarity_score', sa.Integer(), default=3),
        sa.Column('safety_score', sa.Integer(), default=3),
        sa.Column('overall_score', sa.Float(), default=0),
        sa.Column('quality_level', sa.String(length=2), default='C'),
        sa.Column('review_notes', sa.Text(), default=''),
        sa.Column('issue_type', sa.String(length=30), default=''),
        sa.Column('root_cause', sa.String(length=30), default=''),
        sa.Column('review_round', sa.Integer(), default=1),
        sa.Column('is_calibration', sa.Boolean(), default=False),
        sa.Column('disagreement_with_auto', sa.Float(), default=0),
        sa.Column('created_at', sa.DateTime(), nullable=True),
    )

    op.create_table(
        'quality_daily_stats',
        sa.Column('id', sa.String(length=36), primary_key=True),
        sa.Column('stat_date', sa.Date(), nullable=False, unique=True, index=True),
        sa.Column('total_answers', sa.Integer(), default=0),
        sa.Column('auto_evaluated', sa.Integer(), default=0),
        sa.Column('llm_judged', sa.Integer(), default=0),
        sa.Column('manual_reviewed', sa.Integer(), default=0),
        sa.Column('level_a_count', sa.Integer(), default=0),
        sa.Column('level_b_count', sa.Integer(), default=0),
        sa.Column('level_c_count', sa.Integer(), default=0),
        sa.Column('level_d_count', sa.Integer(), default=0),
        sa.Column('level_e_count', sa.Integer(), default=0),
        sa.Column('avg_overall_score', sa.Float(), default=0),
        sa.Column('avg_accuracy', sa.Float(), default=0),
        sa.Column('avg_relevance', sa.Float(), default=0),
        sa.Column('avg_completeness', sa.Float(), default=0),
        sa.Column('avg_clarity', sa.Float(), default=0),
        sa.Column('avg_safety', sa.Float(), default=0),
        sa.Column('total_positive', sa.Integer(), default=0),
        sa.Column('total_negative', sa.Integer(), default=0),
        sa.Column('positive_rate', sa.Float(), default=0),
        sa.Column('hallucination_rate', sa.Float(), default=0),
        sa.Column('blocked_count', sa.Integer(), default=0),
        sa.Column('feedback_reason_distribution', sa.Text(), default='{}'),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
    )


def downgrade():
    op.drop_table('quality_daily_stats')
    op.drop_table('quality_reviews')
    op.drop_table('quality_evaluations')

    with op.batch_alter_table('chat_messages', schema=None) as batch_op:
        batch_op.drop_column('quality_details')
        batch_op.drop_column('quality_level')
        batch_op.drop_column('quality_score')
        batch_op.drop_column('conversation_rating')
        batch_op.drop_column('feedback_detail')
        batch_op.drop_column('feedback_reason')
