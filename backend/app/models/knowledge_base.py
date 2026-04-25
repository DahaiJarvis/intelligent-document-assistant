import uuid
from datetime import datetime, timezone

from app.extensions import db


class KnowledgeBase(db.Model):
    """
    知识库模型 - 管理文档集合和检索配置

    每个知识库包含一组相关文档，拥有独立的向量索引和BM25索引。
    支持多种分块策略和检索参数配置。
    """

    __tablename__ = "knowledge_bases"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, default="")
    chunk_strategy = db.Column(
        db.String(20), default="by_semantic"
    )
    chunk_size = db.Column(db.Integer, default=512)
    chunk_overlap = db.Column(db.Integer, default=50)
    top_k = db.Column(db.Integer, default=5)
    similarity_threshold = db.Column(db.Float, default=0.5)
    is_public = db.Column(db.Boolean, default=True)
    access_level = db.Column(db.String(20), default="personal")
    department_id = db.Column(db.String(36), db.ForeignKey("departments.id"), nullable=True)
    owner_id = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=False)
    document_count = db.Column(db.Integer, default=0)
    total_chunks = db.Column(db.Integer, default=0)
    status = db.Column(db.String(20), default="active")
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    documents = db.relationship("Document", backref="knowledge_base", lazy="dynamic")
    department = db.relationship("Department", backref=db.backref("knowledge_bases", lazy="dynamic"))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "chunk_strategy": self.chunk_strategy,
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
            "top_k": self.top_k,
            "similarity_threshold": self.similarity_threshold,
            "is_public": self.is_public,
            "access_level": self.access_level,
            "department_id": self.department_id,
            "department_name": self.department.name if self.department else None,
            "owner_id": self.owner_id,
            "document_count": self.document_count,
            "total_chunks": self.total_chunks,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
