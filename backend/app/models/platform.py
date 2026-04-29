"""
开放平台数据模型

支持M4.2开放平台与生态的四大核心功能：
1. API密钥管理 - 开放平台API访问凭证
2. 插件市场 - 第三方插件上传、审核、分发
3. 多租户SaaS - 租户隔离与配额管理
4. 按量计费 - API调用计费与账单记录
"""

import uuid
import hashlib
import secrets
from datetime import datetime, timezone

from app.extensions import db


class APIKey(db.Model):
    """
    API密钥模型 - 开放平台API访问凭证

    支持功能：
    - API密钥创建/吊销/轮换
    - 按密钥的调用频率限制
    - 调用统计与配额管理
    - 密钥权限范围控制
    """

    __tablename__ = "api_keys"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id = db.Column(
        db.String(36), db.ForeignKey("tenants.id"), nullable=False, index=True
    )
    name = db.Column(db.String(100), nullable=False)
    key_prefix = db.Column(db.String(8), nullable=False, index=True)
    key_hash = db.Column(db.String(64), nullable=False, unique=True)
    secret = db.Column(db.String(64), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="active")
    scopes = db.Column(db.Text, nullable=True, default="read")
    rate_limit = db.Column(db.Integer, nullable=False, default=100)
    total_calls = db.Column(db.Integer, nullable=False, default=0)
    last_used_at = db.Column(db.DateTime, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    tenant = db.relationship("Tenant", backref=db.backref("api_keys", lazy="dynamic"))

    @staticmethod
    def generate_key_pair() -> dict:
        """
        生成API密钥对

        返回格式：
        - key: ida_xxxx... 完整密钥（仅创建时可见）
        - key_prefix: 前8位，用于展示和检索
        - key_hash: SHA256哈希，用于验证
        - secret: 随机密钥，用于签名
        """
        raw_key = f"ida_{secrets.token_hex(24)}"
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        key_prefix = raw_key[:8]
        secret = secrets.token_hex(32)
        return {
            "key": raw_key,
            "key_prefix": key_prefix,
            "key_hash": key_hash,
            "secret": secret,
        }

    @staticmethod
    def hash_key(raw_key: str) -> str:
        """计算API密钥的SHA256哈希"""
        return hashlib.sha256(raw_key.encode()).hexdigest()

    def to_dict(self, include_sensitive: bool = False) -> dict:
        result = {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "name": self.name,
            "key_prefix": self.key_prefix,
            "status": self.status,
            "scopes": self.scopes,
            "rate_limit": self.rate_limit,
            "total_calls": self.total_calls,
            "last_used_at": self.last_used_at.isoformat() if self.last_used_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_sensitive:
            result["key_hash"] = self.key_hash
            result["secret"] = self.secret
        return result


class Plugin(db.Model):
    """
    插件模型 - 第三方插件上传、审核、分发

    插件生命周期：
    1. 上传 -> pending（待审核）
    2. 审核 -> approved/rejected
    3. 发布 -> published
    4. 下架 -> unpublished
    5. 禁用 -> disabled

    支持功能：
    - 插件元数据管理（名称/描述/版本/作者）
    - 插件审核流程
    - 插件安装/卸载
    - 插件评分与下载统计
    """

    __tablename__ = "plugins"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = db.Column(db.String(100), nullable=False, unique=True)
    display_name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    version = db.Column(db.String(20), nullable=False)
    author = db.Column(db.String(100), nullable=False)
    author_email = db.Column(db.String(120), nullable=True)
    category = db.Column(db.String(50), nullable=False, default="industry")
    industry = db.Column(db.String(50), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="pending")
    package_path = db.Column(db.String(500), nullable=True)
    icon_url = db.Column(db.String(500), nullable=True)
    homepage_url = db.Column(db.String(500), nullable=True)
    config_schema = db.Column(db.Text, nullable=True)
    entry_module = db.Column(db.String(200), nullable=False)
    permissions = db.Column(db.Text, nullable=True)
    min_platform_version = db.Column(db.String(20), nullable=True)
    max_platform_version = db.Column(db.String(20), nullable=True)
    download_count = db.Column(db.Integer, nullable=False, default=0)
    rating_score = db.Column(db.Float, nullable=False, default=0.0)
    rating_count = db.Column(db.Integer, nullable=False, default=0)
    review_comment = db.Column(db.Text, nullable=True)
    reviewed_by = db.Column(db.String(36), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    submitted_by = db.Column(db.String(36), nullable=False)
    tenant_id = db.Column(
        db.String(36), db.ForeignKey("tenants.id"), nullable=True, index=True
    )
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    tenant = db.relationship("Tenant", backref=db.backref("plugins", lazy="dynamic"))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "version": self.version,
            "author": self.author,
            "author_email": self.author_email,
            "category": self.category,
            "industry": self.industry,
            "status": self.status,
            "icon_url": self.icon_url,
            "homepage_url": self.homepage_url,
            "config_schema": self.config_schema,
            "entry_module": self.entry_module,
            "permissions": self.permissions,
            "min_platform_version": self.min_platform_version,
            "max_platform_version": self.max_platform_version,
            "download_count": self.download_count,
            "rating_score": self.rating_score,
            "rating_count": self.rating_count,
            "review_comment": self.review_comment,
            "reviewed_by": self.reviewed_by,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "submitted_by": self.submitted_by,
            "tenant_id": self.tenant_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class Tenant(db.Model):
    """
    租户模型 - 多租户SaaS隔离与配额管理

    租户层级：
    - free: 免费版，基础配额
    - standard: 标准版，扩展配额
    - professional: 专业版，高配额
    - enterprise: 企业版，无限配额

    支持功能：
    - 租户数据隔离
    - 配额限制与用量追踪
    - 按量计费
    - 租户级配置
    """

    __tablename__ = "tenants"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name = db.Column(db.String(100), nullable=False)
    code = db.Column(db.String(50), nullable=False, unique=True)
    tier = db.Column(db.String(20), nullable=False, default="free")
    status = db.Column(db.String(20), nullable=False, default="active")
    contact_name = db.Column(db.String(100), nullable=True)
    contact_email = db.Column(db.String(120), nullable=True)
    contact_phone = db.Column(db.String(20), nullable=True)
    config = db.Column(db.Text, nullable=True)
    max_api_keys = db.Column(db.Integer, nullable=False, default=5)
    max_plugins = db.Column(db.Integer, nullable=False, default=10)
    expires_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "code": self.code,
            "tier": self.tier,
            "status": self.status,
            "contact_name": self.contact_name,
            "contact_email": self.contact_email,
            "contact_phone": self.contact_phone,
            "config": self.config,
            "max_api_keys": self.max_api_keys,
            "max_plugins": self.max_plugins,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    @property
    def is_active(self) -> bool:
        if self.status != "active":
            return False
        if self.expires_at and datetime.now(timezone.utc) > self.expires_at.replace(tzinfo=timezone.utc):
            return False
        return True


class TenantQuota(db.Model):
    """
    租户配额模型 - 按量计费与用量追踪

    配额维度：
    - api_calls: API调用次数
    - documents: 文档处理数量
    - storage: 存储空间(MB)
    - knowledge_bases: 知识库数量
    - team_members: 团队成员数
    """

    __tablename__ = "tenant_quotas"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id = db.Column(
        db.String(36), db.ForeignKey("tenants.id"), nullable=False, index=True
    )
    quota_type = db.Column(db.String(50), nullable=False)
    quota_limit = db.Column(db.Integer, nullable=False, default=0)
    quota_used = db.Column(db.Integer, nullable=False, default=0)
    period = db.Column(db.String(20), nullable=False, default="monthly")
    reset_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        db.UniqueConstraint("tenant_id", "quota_type", "period", name="uq_tenant_quota_type_period"),
    )

    tenant = db.relationship("Tenant", backref=db.backref("quotas", lazy="dynamic"))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "quota_type": self.quota_type,
            "quota_limit": self.quota_limit,
            "quota_used": self.quota_used,
            "period": self.period,
            "usage_rate": round(self.quota_used / self.quota_limit, 4) if self.quota_limit > 0 else 0,
            "reset_at": self.reset_at.isoformat() if self.reset_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    @property
    def is_exceeded(self) -> bool:
        """检查配额是否已超限"""
        if self.quota_limit <= 0:
            return False
        return self.quota_used >= self.quota_limit

    @property
    def remaining(self) -> int:
        """剩余配额"""
        return max(0, self.quota_limit - self.quota_used)


class BillingRecord(db.Model):
    """
    计费记录模型 - 按量计费账单明细

    计费类型：
    - api_call: API调用计费
    - document: 文档处理计费
    - storage: 存储空间计费
    - plugin: 插件使用计费
    - subscription: 订阅费用
    """

    __tablename__ = "billing_records"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id = db.Column(
        db.String(36), db.ForeignKey("tenants.id"), nullable=False, index=True
    )
    billing_type = db.Column(db.String(50), nullable=False)
    description = db.Column(db.String(500), nullable=True)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    unit_price = db.Column(db.Float, nullable=False, default=0.0)
    total_amount = db.Column(db.Float, nullable=False, default=0.0)
    currency = db.Column(db.String(3), nullable=False, default="CNY")
    status = db.Column(db.String(20), nullable=False, default="pending")
    period_start = db.Column(db.DateTime, nullable=True)
    period_end = db.Column(db.DateTime, nullable=True)
    paid_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    tenant = db.relationship("Tenant", backref=db.backref("billing_records", lazy="dynamic"))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "billing_type": self.billing_type,
            "description": self.description,
            "quantity": self.quantity,
            "unit_price": self.unit_price,
            "total_amount": self.total_amount,
            "currency": self.currency,
            "status": self.status,
            "period_start": self.period_start.isoformat() if self.period_start else None,
            "period_end": self.period_end.isoformat() if self.period_end else None,
            "paid_at": self.paid_at.isoformat() if self.paid_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class PluginInstallation(db.Model):
    """
    插件安装记录 - 租户维度的插件安装/卸载追踪
    """

    __tablename__ = "plugin_installations"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id = db.Column(
        db.String(36), db.ForeignKey("tenants.id"), nullable=False, index=True
    )
    plugin_id = db.Column(
        db.String(36), db.ForeignKey("plugins.id"), nullable=False, index=True
    )
    status = db.Column(db.String(20), nullable=False, default="installed")
    config = db.Column(db.Text, nullable=True)
    installed_by = db.Column(db.String(36), nullable=False)
    installed_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    uninstalled_at = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        db.UniqueConstraint("tenant_id", "plugin_id", name="uq_tenant_plugin"),
    )

    tenant = db.relationship("Tenant", backref=db.backref("installations", lazy="dynamic"))
    plugin = db.relationship("Plugin", backref=db.backref("installations", lazy="dynamic"))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "plugin_id": self.plugin_id,
            "plugin_name": self.plugin.name if self.plugin else None,
            "status": self.status,
            "config": self.config,
            "installed_by": self.installed_by,
            "installed_at": self.installed_at.isoformat() if self.installed_at else None,
            "uninstalled_at": self.uninstalled_at.isoformat() if self.uninstalled_at else None,
        }


class APIAccessLog(db.Model):
    """
    API访问日志 - 记录所有开放平台API调用

    用于：
    - 调用统计与配额扣减
    - 安全审计与异常检测
    - 计费依据
    """

    __tablename__ = "api_access_logs"

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    api_key_id = db.Column(db.String(36), nullable=False, index=True)
    tenant_id = db.Column(db.String(36), nullable=False, index=True)
    endpoint = db.Column(db.String(200), nullable=False)
    method = db.Column(db.String(10), nullable=False)
    status_code = db.Column(db.Integer, nullable=False)
    response_time = db.Column(db.Float, nullable=True)
    ip_address = db.Column(db.String(45), nullable=True)
    user_agent = db.Column(db.String(500), nullable=True)
    request_params = db.Column(db.Text, nullable=True)
    error_message = db.Column(db.String(500), nullable=True)
    created_at = db.Column(
        db.DateTime, default=lambda: datetime.now(timezone.utc), index=True
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "api_key_id": self.api_key_id,
            "tenant_id": self.tenant_id,
            "endpoint": self.endpoint,
            "method": self.method,
            "status_code": self.status_code,
            "response_time": self.response_time,
            "ip_address": self.ip_address,
            "user_agent": self.user_agent,
            "error_message": self.error_message,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
