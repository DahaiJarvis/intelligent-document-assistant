"""
质量评估数据库模型

模型组成：
    - QualityEvaluation: 自动化测评详细结果
    - QualityReview: 人工审核记录
    - QualityDailyStats: 每日质量统计
"""

import uuid
from datetime import datetime, timezone

from app.extensions import db


class QualityEvaluation(db.Model):
    """质量评估记录 - 存储每次自动化测评的详细结果"""

    __tablename__ = "quality_evaluations"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    message_id = db.Column(db.String(36), db.ForeignKey("chat_messages.id"), nullable=False, index=True)
    session_id = db.Column(db.String(36), db.ForeignKey("chat_sessions.id"), nullable=False, index=True)

    overall_score = db.Column(db.Float, default=0)
    quality_level = db.Column(db.String(2), default="C")

    accuracy_score = db.Column(db.Float, default=0)
    relevance_score = db.Column(db.Float, default=0)
    completeness_score = db.Column(db.Float, default=0)
    clarity_score = db.Column(db.Float, default=0)
    safety_score = db.Column(db.Float, default=0)

    faithfulness = db.Column(db.Float, default=0)
    hallucination_rate = db.Column(db.Float, default=0)
    answer_relevance = db.Column(db.Float, default=0)
    intent_match = db.Column(db.Boolean, default=False)
    information_coverage = db.Column(db.Float, default=0)
    answer_completeness = db.Column(db.Float, default=0)

    keyword_check_passed = db.Column(db.Boolean, default=True)
    keyword_flags = db.Column(db.Text, default="[]")
    sensitive_check_passed = db.Column(db.Boolean, default=True)
    sensitive_categories = db.Column(db.Text, default="[]")

    semantic_similarity_aq = db.Column(db.Float, default=0)
    semantic_similarity_ac = db.Column(db.Float, default=0)
    semantic_similarity_cq = db.Column(db.Float, default=0)

    eval_method = db.Column(db.String(20), default="auto")
    action_taken = db.Column(db.String(20), default="normal")
    eval_duration_ms = db.Column(db.Float, default=0)

    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict:
        import json

        return {
            "id": self.id,
            "message_id": self.message_id,
            "session_id": self.session_id,
            "overall_score": self.overall_score,
            "quality_level": self.quality_level,
            "accuracy_score": self.accuracy_score,
            "relevance_score": self.relevance_score,
            "completeness_score": self.completeness_score,
            "clarity_score": self.clarity_score,
            "safety_score": self.safety_score,
            "faithfulness": self.faithfulness,
            "hallucination_rate": self.hallucination_rate,
            "answer_relevance": self.answer_relevance,
            "intent_match": self.intent_match,
            "information_coverage": self.information_coverage,
            "answer_completeness": self.answer_completeness,
            "keyword_check_passed": self.keyword_check_passed,
            "keyword_flags": json.loads(self.keyword_flags) if self.keyword_flags else [],
            "sensitive_check_passed": self.sensitive_check_passed,
            "sensitive_categories": json.loads(self.sensitive_categories) if self.sensitive_categories else [],
            "semantic_similarity_aq": self.semantic_similarity_aq,
            "semantic_similarity_ac": self.semantic_similarity_ac,
            "semantic_similarity_cq": self.semantic_similarity_cq,
            "eval_method": self.eval_method,
            "action_taken": self.action_taken,
            "eval_duration_ms": self.eval_duration_ms,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class QualityReview(db.Model):
    """人工审核记录 - 存储审核员评分和归因"""

    __tablename__ = "quality_reviews"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    evaluation_id = db.Column(db.String(36), db.ForeignKey("quality_evaluations.id"), nullable=False, index=True)
    message_id = db.Column(db.String(36), db.ForeignKey("chat_messages.id"), nullable=False, index=True)
    reviewer_id = db.Column(db.String(36), nullable=False, index=True)

    accuracy_score = db.Column(db.Integer, default=3)
    relevance_score = db.Column(db.Integer, default=3)
    completeness_score = db.Column(db.Integer, default=3)
    clarity_score = db.Column(db.Integer, default=3)
    safety_score = db.Column(db.Integer, default=3)

    overall_score = db.Column(db.Float, default=0)
    quality_level = db.Column(db.String(2), default="C")

    review_notes = db.Column(db.Text, default="")
    issue_type = db.Column(db.String(30), default="")
    root_cause = db.Column(db.String(30), default="")

    review_round = db.Column(db.Integer, default=1)
    is_calibration = db.Column(db.Boolean, default=False)
    disagreement_with_auto = db.Column(db.Float, default=0)

    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "evaluation_id": self.evaluation_id,
            "message_id": self.message_id,
            "reviewer_id": self.reviewer_id,
            "accuracy_score": self.accuracy_score,
            "relevance_score": self.relevance_score,
            "completeness_score": self.completeness_score,
            "clarity_score": self.clarity_score,
            "safety_score": self.safety_score,
            "overall_score": self.overall_score,
            "quality_level": self.quality_level,
            "review_notes": self.review_notes,
            "issue_type": self.issue_type,
            "root_cause": self.root_cause,
            "review_round": self.review_round,
            "is_calibration": self.is_calibration,
            "disagreement_with_auto": self.disagreement_with_auto,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class QualityDailyStats(db.Model):
    """每日质量统计 - 聚合每日质量评估数据"""

    __tablename__ = "quality_daily_stats"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    stat_date = db.Column(db.Date, nullable=False, unique=True, index=True)

    total_answers = db.Column(db.Integer, default=0)
    auto_evaluated = db.Column(db.Integer, default=0)
    llm_judged = db.Column(db.Integer, default=0)
    manual_reviewed = db.Column(db.Integer, default=0)

    level_a_count = db.Column(db.Integer, default=0)
    level_b_count = db.Column(db.Integer, default=0)
    level_c_count = db.Column(db.Integer, default=0)
    level_d_count = db.Column(db.Integer, default=0)
    level_e_count = db.Column(db.Integer, default=0)

    avg_overall_score = db.Column(db.Float, default=0)
    avg_accuracy = db.Column(db.Float, default=0)
    avg_relevance = db.Column(db.Float, default=0)
    avg_completeness = db.Column(db.Float, default=0)
    avg_clarity = db.Column(db.Float, default=0)
    avg_safety = db.Column(db.Float, default=0)

    total_positive = db.Column(db.Integer, default=0)
    total_negative = db.Column(db.Integer, default=0)
    positive_rate = db.Column(db.Float, default=0)

    hallucination_rate = db.Column(db.Float, default=0)
    blocked_count = db.Column(db.Integer, default=0)

    feedback_reason_distribution = db.Column(db.Text, default="{}")

    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        import json

        return {
            "id": self.id,
            "stat_date": self.stat_date.isoformat() if self.stat_date else None,
            "total_answers": self.total_answers,
            "auto_evaluated": self.auto_evaluated,
            "llm_judged": self.llm_judged,
            "manual_reviewed": self.manual_reviewed,
            "level_a_count": self.level_a_count,
            "level_b_count": self.level_b_count,
            "level_c_count": self.level_c_count,
            "level_d_count": self.level_d_count,
            "level_e_count": self.level_e_count,
            "avg_overall_score": self.avg_overall_score,
            "avg_accuracy": self.avg_accuracy,
            "avg_relevance": self.avg_relevance,
            "avg_completeness": self.avg_completeness,
            "avg_clarity": self.avg_clarity,
            "avg_safety": self.avg_safety,
            "total_positive": self.total_positive,
            "total_negative": self.total_negative,
            "positive_rate": self.positive_rate,
            "hallucination_rate": self.hallucination_rate,
            "blocked_count": self.blocked_count,
            "feedback_reason_distribution": json.loads(self.feedback_reason_distribution) if self.feedback_reason_distribution else {},
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
