import uuid
from datetime import datetime, timezone

from app.extensions import db


class KBPermission(db.Model):
    """
    知识库权限模型 - 控制用户对知识库的访问权限

    权限级别：
    - viewer: 只读，可查看和检索知识库内容
    - editor: 可编辑，可上传/删除文档
    - admin: 管理员，可管理知识库设置和成员权限
    """

    __tablename__ = "kb_permissions"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    knowledge_base_id = db.Column(
        db.String(36), db.ForeignKey("knowledge_bases.id"), nullable=False, index=True
    )
    user_id = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=False, index=True)
    permission = db.Column(db.String(20), nullable=False, default="viewer")
    granted_by = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=True)
    granted_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        db.UniqueConstraint("knowledge_base_id", "user_id", name="uq_kb_user_permission"),
    )

    knowledge_base = db.relationship("KnowledgeBase", backref=db.backref("permissions", lazy="dynamic"))
    user = db.relationship("User", foreign_keys=[user_id])
    granted_by_user = db.relationship("User", foreign_keys=[granted_by])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "knowledge_base_id": self.knowledge_base_id,
            "user_id": self.user_id,
            "username": self.user.username if self.user else None,
            "permission": self.permission,
            "granted_by": self.granted_by,
            "granted_by_username": self.granted_by_user.username if self.granted_by_user else None,
            "granted_at": self.granted_at.isoformat() if self.granted_at else None,
        }
