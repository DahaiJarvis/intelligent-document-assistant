from datetime import datetime, timezone
from app.extensions import db


class ChunkRegistry(db.Model):
    """
    分块注册表 - 记录每个文档分块的索引状态

    用途：
    1. 增量更新：通过content_hash检测文档变化，只更新变化的分块
    2. 状态追踪：记录每个分块的索引状态（pending/indexed/error）
    3. 快速查找：通过document_id快速定位所有相关分块
    4. 去重：防止重复索引相同内容的分块

    设计要点：
    - content_hash：分块内容的SHA256哈希，用于检测变化
    - document_hash：文档整体的哈希，用于快速判断文档是否变化
    - index_status：索引状态，支持增量更新流程控制
    """

    __tablename__ = "chunk_registry"

    id = db.Column(db.String(36), primary_key=True)
    document_id = db.Column(db.String(36), db.ForeignKey("documents.id"), nullable=False, index=True)
    knowledge_base_id = db.Column(db.String(36), nullable=False, index=True)
    chunk_index = db.Column(db.Integer, nullable=False)
    content_hash = db.Column(db.String(64), nullable=False, index=True)
    chunk_strategy = db.Column(db.String(20), nullable=True)
    index_status = db.Column(db.String(20), default="pending", nullable=False)
    vector_id = db.Column(db.String(100), nullable=True)
    bm25_indexed = db.Column(db.Boolean, default=False)
    kg_indexed = db.Column(db.Boolean, default=False)
    chapter_title = db.Column(db.String(500), nullable=True)
    document_type = db.Column(db.String(50), nullable=True)
    key_entities = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        db.UniqueConstraint("document_id", "chunk_index", name="uq_doc_chunk"),
        db.Index("ix_chunk_content_hash", "content_hash"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "document_id": self.document_id,
            "knowledge_base_id": self.knowledge_base_id,
            "chunk_index": self.chunk_index,
            "content_hash": self.content_hash,
            "chunk_strategy": self.chunk_strategy,
            "index_status": self.index_status,
            "vector_id": self.vector_id,
            "bm25_indexed": self.bm25_indexed,
            "kg_indexed": self.kg_indexed,
            "chapter_title": self.chapter_title,
            "document_type": self.document_type,
            "key_entities": self.key_entities,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
