import uuid
from datetime import datetime, timezone

from app.extensions import db


class ChatSession(db.Model):
    """
    对话会话模型 - 管理用户与系统的多轮对话

    每个会话关联一个知识库，包含多条消息记录。
    支持上下文关联的多轮对话。
    """

    __tablename__ = "chat_sessions"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=False, index=True)
    knowledge_base_id = db.Column(
        db.String(36), db.ForeignKey("knowledge_bases.id"), nullable=True
    )
    title = db.Column(db.String(200), default="新对话")
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    messages = db.relationship(
        "ChatMessage", backref="session", lazy="dynamic", order_by="ChatMessage.created_at"
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "knowledge_base_id": self.knowledge_base_id,
            "title": self.title,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ChatMessage(db.Model):
    """
    对话消息模型 - 记录每轮对话的详细信息

    字段说明：
    - role: 消息角色（user/assistant/system）
    - content: 消息内容
    - sources: 引用来源，JSON格式存储检索到的文档片段信息
    - token_count: 本轮消耗的Token数量
    - route_type: 路由类型（rag/agent），标识该回答的生成路径
    """

    __tablename__ = "chat_messages"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    session_id = db.Column(
        db.String(36), db.ForeignKey("chat_sessions.id"), nullable=False, index=True
    )
    role = db.Column(db.String(20), nullable=False)
    content = db.Column(db.Text, nullable=False)
    sources = db.Column(db.Text, default="[]")
    token_count = db.Column(db.Integer, default=0)
    route_type = db.Column(db.String(20), default="rag")
    feedback = db.Column(db.String(10), nullable=True)
    feedback_reason = db.Column(db.String(50), nullable=True)
    feedback_detail = db.Column(db.Text, nullable=True)
    conversation_rating = db.Column(db.Integer, nullable=True)
    quality_score = db.Column(db.Float, nullable=True)
    quality_level = db.Column(db.String(2), nullable=True)
    quality_details = db.Column(db.Text, nullable=True)
    retrieval_sources = db.Column(db.Text, nullable=True)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc)
    )

    def to_dict(self) -> dict:
        import json

        sources_list = []
        if self.sources:
            try:
                sources_list = json.loads(self.sources)
            except (json.JSONDecodeError, TypeError):
                sources_list = []

        return {
            "id": self.id,
            "session_id": self.session_id,
            "role": self.role,
            "content": self.content,
            "sources": sources_list,
            "token_count": self.token_count,
            "route_type": self.route_type,
            "feedback": self.feedback,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class TokenUsage(db.Model):
    """
    Token使用统计模型 - 跟踪每次LLM调用的Token消耗

    用于成本分析和用量监控，支持按用户、按时间段统计。
    """

    __tablename__ = "token_usages"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=False, index=True)
    session_id = db.Column(db.String(36), nullable=True)
    model_name = db.Column(db.String(100), nullable=False)
    prompt_tokens = db.Column(db.Integer, default=0)
    completion_tokens = db.Column(db.Integer, default=0)
    total_tokens = db.Column(db.Integer, default=0)
    request_type = db.Column(db.String(50), default="qa")
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), index=True
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "model_name": self.model_name,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "request_type": self.request_type,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
