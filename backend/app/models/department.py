import uuid
from datetime import datetime, timezone

from app.extensions import db


class Department(db.Model):
    """
    部门模型 - 企业组织架构中的部门

    用于实现部门级知识库权限控制：
    - 部门级知识库仅对该部门成员和授权人员可见
    - 支持多级部门结构（parent_id）
    """

    __tablename__ = "departments"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, default="")
    parent_id = db.Column(db.String(36), db.ForeignKey("departments.id"), nullable=True)
    manager_id = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=True)
    status = db.Column(db.String(20), default="active")
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    parent = db.relationship("Department", remote_side=[id], backref=db.backref("children", lazy="dynamic"))
    manager = db.relationship("User", foreign_keys=[manager_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "parent_id": self.parent_id,
            "manager_id": self.manager_id,
            "manager_name": self.manager.username if self.manager else None,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


department_members = db.Table(
    "department_members",
    db.Column("department_id", db.String(36), db.ForeignKey("departments.id"), primary_key=True),
    db.Column("user_id", db.String(36), db.ForeignKey("users.id"), primary_key=True),
    db.Column("joined_at", db.DateTime, default=lambda: datetime.now(timezone.utc)),
)
