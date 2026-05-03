import uuid
from datetime import datetime, timezone

from app.extensions import db


class User(db.Model):
    """
    用户模型 - 支持RBAC权限控制

    角色层级：
    - super_admin: 超级管理员，拥有所有权限，可创建用户、重置密码、管理所有资源
    - admin: 管理员，可管理知识库和查看系统信息
    - user: 普通用户，只能使用问答和管理自己的知识库

    字段说明：
    - id: 用户唯一标识，UUID格式
    - username: 用户名，唯一索引
    - email: 邮箱，唯一索引
    - password_hash: bcrypt加密的密码哈希
    - role: 角色（super_admin/admin/user），用于RBAC权限判断
    - platform_uid: 主平台用户标识（如飞书uid），用于统一身份源关联
    - is_active: 账户是否激活
    - login_attempts: 连续登录失败次数，用于账户锁定
    - locked_until: 账户锁定截止时间
    """

    __tablename__ = "users"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=True, index=True)
    password_hash = db.Column(db.String(128), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="user")
    platform_uid = db.Column(db.String(64), unique=True, nullable=True, index=True)
    is_active = db.Column(db.Boolean, default=True)
    login_attempts = db.Column(db.Integer, default=0)
    locked_until = db.Column(db.DateTime, nullable=True)
    must_change_password = db.Column(db.Boolean, default=False)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc)
    )
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    departments = db.relationship(
        "Department",
        secondary="department_members",
        backref=db.backref("members", lazy="dynamic"),
        lazy="dynamic",
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "username": self.username,
            "email": self.email,
            "role": self.role,
            "platform_uid": self.platform_uid,
            "is_active": self.is_active,
            "must_change_password": self.must_change_password,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    @property
    def is_admin(self) -> bool:
        return self.role in ("admin", "super_admin")

    @property
    def is_super_admin(self) -> bool:
        return self.role == "super_admin"

    @property
    def is_locked(self) -> bool:
        if self.locked_until is None:
            return False
        return datetime.now(timezone.utc) < self.locked_until
