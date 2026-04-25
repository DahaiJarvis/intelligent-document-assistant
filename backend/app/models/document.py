import uuid
from datetime import datetime, timezone

from app.extensions import db


document_tags = db.Table(
    "document_tags",
    db.Column("document_id", db.String(36), db.ForeignKey("documents.id"), primary_key=True),
    db.Column("tag_id", db.String(36), db.ForeignKey("tags.id"), primary_key=True),
)


class Tag(db.Model):
    __tablename__ = "tags"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = db.Column(db.String(100), unique=True, nullable=False)

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name}


class Document(db.Model):
    """
    文档模型 - 跟踪知识库中的文档及其处理状态

    字段说明：
    - content_hash: 文档内容的SHA256哈希，用于增量更新时的差异检测
    - file_path: 文件在服务器上的存储路径
    - status: 处理状态（pending/processing/completed/failed）
    - chunk_count: 分块数量
    - index_version: 索引版本号，用于增量更新
    """

    __tablename__ = "documents"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    knowledge_base_id = db.Column(
        db.String(36), db.ForeignKey("knowledge_bases.id"), nullable=False, index=True
    )
    filename = db.Column(db.String(255), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    file_type = db.Column(db.String(20), nullable=False)
    file_size = db.Column(db.Integer, default=0)
    file_path = db.Column(db.String(500), nullable=False)
    folder_path = db.Column(db.String(500), default="")
    content_hash = db.Column(db.String(64), nullable=True)
    status = db.Column(db.String(20), default="pending")
    chunk_count = db.Column(db.Integer, default=0)
    index_version = db.Column(db.Integer, default=0)
    error_message = db.Column(db.Text, nullable=True)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    tags = db.relationship("Tag", secondary=document_tags, backref="documents")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "knowledge_base_id": self.knowledge_base_id,
            "filename": self.filename,
            "original_filename": self.original_filename,
            "file_type": self.file_type,
            "file_size": self.file_size,
            "folder_path": self.folder_path or "",
            "status": self.status,
            "chunk_count": self.chunk_count,
            "index_version": self.index_version,
            "error_message": self.error_message,
            "tags": [tag.to_dict() for tag in self.tags],
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
