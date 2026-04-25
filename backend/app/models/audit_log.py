from datetime import datetime, timezone
from app.extensions import db


class AuditLog(db.Model):
    """
    操作审计日志模型 - 记录系统中所有关键操作

    审计范围：
    1. 用户操作：登录、登出、密码修改
    2. 知识库操作：创建、更新、删除、索引重建
    3. 文档操作：上传、删除
    4. 管理操作：用户创建、权限变更、角色修改
    5. 系统操作：配置变更、服务启停

    设计要点：
    - 独立存储，不与业务数据混合
    - 不可篡改：仅支持INSERT，不支持UPDATE/DELETE
    - 保留完整上下文：操作者、目标、结果、IP、时间
    """

    __tablename__ = "audit_logs"

    id = db.Column(db.String(36), primary_key=True)
    timestamp = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), index=True, nullable=False
    )
    user_id = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=True, index=True)
    username = db.Column(db.String(80), nullable=True)
    action = db.Column(db.String(50), nullable=False, index=True)
    resource_type = db.Column(db.String(50), nullable=False)
    resource_id = db.Column(db.String(36), nullable=True)
    detail = db.Column(db.Text, nullable=True)
    ip_address = db.Column(db.String(45), nullable=True)
    user_agent = db.Column(db.String(500), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="success")
    error_message = db.Column(db.Text, nullable=True)

    def to_dict(self):
        return {
            "id": self.id,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "user_id": self.user_id,
            "username": self.username,
            "action": self.action,
            "resource_type": self.resource_type,
            "resource_id": self.resource_id,
            "detail": self.detail,
            "ip_address": self.ip_address,
            "status": self.status,
            "error_message": self.error_message,
        }
