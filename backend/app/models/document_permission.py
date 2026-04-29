"""
文档权限管理模型

实现内容级文档权限控制，支持：
1. 文档级权限：控制用户对文档的访问权限
2. 内容级权限：控制用户对文档中特定内容区域的访问权限
3. 动态权限：支持权限的临时授予和自动过期
4. 权限变更审计：记录所有权限变更操作，100%覆盖

权限级别：
- deny: 禁止访问
- read: 只读
- comment: 可评论
- edit: 可编辑
- admin: 管理权限
"""

import uuid
from datetime import datetime, timezone

from app.extensions import db


class DocumentPermission(db.Model):
    """
    文档权限模型 - 控制用户对文档的访问权限

    支持文档级和内容级权限控制：
    - scope=document: 文档级权限，控制整个文档的访问
    - scope=content: 内容级权限，控制文档特定区域的访问
    """

    __tablename__ = "document_permissions"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id = db.Column(
        db.String(36), db.ForeignKey("documents.id"), nullable=False, index=True
    )
    user_id = db.Column(
        db.String(36), db.ForeignKey("users.id"), nullable=False, index=True
    )
    permission = db.Column(db.String(20), nullable=False, default="read")
    scope = db.Column(db.String(20), nullable=False, default="document")
    content_selector = db.Column(db.String(500), nullable=True)
    granted_by = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=True)
    granted_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    expires_at = db.Column(db.DateTime, nullable=True)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        db.UniqueConstraint(
            "document_id", "user_id", "scope", "content_selector",
            name="uq_doc_user_scope_content",
        ),
    )

    document = db.relationship("Document", backref=db.backref("doc_permissions", lazy="dynamic"))
    user = db.relationship("User", foreign_keys=[user_id])
    granted_by_user = db.relationship("User", foreign_keys=[granted_by])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "document_id": self.document_id,
            "user_id": self.user_id,
            "username": self.user.username if self.user else None,
            "permission": self.permission,
            "scope": self.scope,
            "content_selector": self.content_selector,
            "granted_by": self.granted_by,
            "granted_by_username": self.granted_by_user.username if self.granted_by_user else None,
            "granted_at": self.granted_at.isoformat() if self.granted_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    @property
    def is_expired(self) -> bool:
        """检查权限是否已过期"""
        if self.expires_at is None:
            return False
        return datetime.now(timezone.utc) > self.expires_at.replace(tzinfo=timezone.utc)

    @property
    def effective_permission(self) -> str:
        """获取有效权限（考虑过期和激活状态）"""
        if not self.is_active or self.is_expired:
            return "deny"
        return self.permission


class PermissionChangeLog(db.Model):
    """
    权限变更审计日志 - 记录所有权限变更操作

    确保100%权限变更审计覆盖：
    - 授予权限
    - 撤销权限
    - 修改权限级别
    - 权限过期
    - 动态权限创建/撤销
    """

    __tablename__ = "permission_change_logs"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id = db.Column(db.String(36), nullable=False, index=True)
    target_user_id = db.Column(db.String(36), nullable=False, index=True)
    operated_by = db.Column(db.String(36), nullable=False)
    change_type = db.Column(db.String(20), nullable=False)
    old_permission = db.Column(db.String(20), nullable=True)
    new_permission = db.Column(db.String(20), nullable=True)
    scope = db.Column(db.String(20), nullable=False, default="document")
    content_selector = db.Column(db.String(500), nullable=True)
    reason = db.Column(db.String(500), nullable=True)
    ip_address = db.Column(db.String(45), nullable=True)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), index=True
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "document_id": self.document_id,
            "target_user_id": self.target_user_id,
            "operated_by": self.operated_by,
            "change_type": self.change_type,
            "old_permission": self.old_permission,
            "new_permission": self.new_permission,
            "scope": self.scope,
            "content_selector": self.content_selector,
            "reason": self.reason,
            "ip_address": self.ip_address,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
