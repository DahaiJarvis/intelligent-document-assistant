"""
准确性追踪数据库模型

模型组成：
    - AccuracyRecord: 声明级验证详细结果
    - AccuracyDailyStats: 每日准确性聚合统计
"""

import json
import uuid
from datetime import datetime, timezone

from app.extensions import db


class AccuracyRecord(db.Model):
    """准确性验证记录 - 存储每次声明级验证的详细结果"""

    __tablename__ = "accuracy_records"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    message_id = db.Column(db.String(36), db.ForeignKey("chat_messages.id"), nullable=False, index=True)
    session_id = db.Column(db.String(36), db.ForeignKey("chat_sessions.id"), nullable=False, index=True)
    kb_id = db.Column(db.String(36), default="", index=True)

    user_query = db.Column(db.Text, default="")
    answer = db.Column(db.Text, default="")

    faithfulness = db.Column(db.Float, default=0.0)
    hallucination_rate = db.Column(db.Float, default=0.0)

    total_claims = db.Column(db.Integer, default=0)
    supported_count = db.Column(db.Integer, default=0)
    unsupported_count = db.Column(db.Integer, default=0)
    uncertain_count = db.Column(db.Integer, default=0)

    action = db.Column(db.String(30), default="")

    claims_detail = db.Column(db.Text, default="[]")
    unsupported_claims = db.Column(db.Text, default="[]")

    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "message_id": self.message_id,
            "session_id": self.session_id,
            "kb_id": self.kb_id,
            "user_query": self.user_query,
            "answer": self.answer[:200],
            "faithfulness": self.faithfulness,
            "hallucination_rate": self.hallucination_rate,
            "total_claims": self.total_claims,
            "supported_count": self.supported_count,
            "unsupported_count": self.unsupported_count,
            "uncertain_count": self.uncertain_count,
            "action": self.action,
            "claims": json.loads(self.claims_detail) if self.claims_detail else [],
            "unsupported_claims": json.loads(self.unsupported_claims) if self.unsupported_claims else [],
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class AccuracyDailyStats(db.Model):
    """每日准确性统计 - 聚合每日声明级验证数据"""

    __tablename__ = "accuracy_daily_stats"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    stat_date = db.Column(db.Date, nullable=False, unique=True, index=True)
    kb_id = db.Column(db.String(36), default="", index=True)

    total_verified = db.Column(db.Integer, default=0)
    total_claims = db.Column(db.Integer, default=0)
    total_supported = db.Column(db.Integer, default=0)
    total_unsupported = db.Column(db.Integer, default=0)

    high_faithfulness_count = db.Column(db.Integer, default=0)
    medium_faithfulness_count = db.Column(db.Integer, default=0)
    low_faithfulness_count = db.Column(db.Integer, default=0)
    high_hallucination_count = db.Column(db.Integer, default=0)

    avg_faithfulness = db.Column(db.Float, default=0.0)
    avg_hallucination_rate = db.Column(db.Float, default=0.0)

    regenerate_count = db.Column(db.Integer, default=0)
    blocked_count = db.Column(db.Integer, default=0)
    flagged_count = db.Column(db.Integer, default=0)

    hallucination_patterns_json = db.Column(db.Text, default="{}")

    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def get_hallucination_patterns(self) -> dict:
        """获取幻觉模式分布"""
        try:
            return json.loads(self.hallucination_patterns_json) if self.hallucination_patterns_json else {}
        except (json.JSONDecodeError, TypeError):
            return {}

    def set_hallucination_patterns(self, patterns: dict) -> None:
        """设置幻觉模式分布"""
        self.hallucination_patterns_json = json.dumps(patterns, ensure_ascii=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "stat_date": self.stat_date.isoformat() if self.stat_date else None,
            "kb_id": self.kb_id,
            "total_verified": self.total_verified,
            "total_claims": self.total_claims,
            "total_supported": self.total_supported,
            "total_unsupported": self.total_unsupported,
            "high_faithfulness_count": self.high_faithfulness_count,
            "medium_faithfulness_count": self.medium_faithfulness_count,
            "low_faithfulness_count": self.low_faithfulness_count,
            "high_hallucination_count": self.high_hallucination_count,
            "avg_faithfulness": round(self.avg_faithfulness, 4),
            "avg_hallucination_rate": round(self.avg_hallucination_rate, 4),
            "regenerate_count": self.regenerate_count,
            "blocked_count": self.blocked_count,
            "flagged_count": self.flagged_count,
            "hallucination_patterns": self.get_hallucination_patterns(),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
