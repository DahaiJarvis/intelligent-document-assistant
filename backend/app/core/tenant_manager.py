"""
多租户SaaS管理引擎 - 租户隔离、配额管理、按量计费

核心功能：
1. 租户全生命周期管理（创建/配置/暂停/恢复/删除）
2. 租户数据隔离（基于tenant_id的数据过滤）
3. 配额管理与用量追踪
4. 按量计费与账单生成
5. 租户层级与定价方案
"""

import json
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from app.utils.logger import logger


# 租户层级与默认配额
# 每个层级定义了：label（展示名称）、description（描述）、max_api_keys（最大密钥数）、
# max_plugins（最大插件数）、quotas（各维度配额限制）、pricing（定价方案）
# -1 表示无限制（企业版）
TENANT_TIERS = {
    "free": {
        "label": "免费版",
        "description": "适合个人用户和小团队试用",
        "max_api_keys": 2,           # 最多2个API密钥
        "max_plugins": 5,            # 最多安装5个插件
        "quotas": {
            "api_calls": {"limit": 1000, "period": "monthly"},       # 每月1000次API调用
            "documents": {"limit": 100, "period": "monthly"},        # 每月100次文档处理
            "storage": {"limit": 500, "period": "monthly"},          # 每月500MB存储
            "knowledge_bases": {"limit": 3, "period": "yearly"},     # 每年3个知识库
            "team_members": {"limit": 3, "period": "yearly"},        # 每年3个团队成员
        },
        "pricing": {
            "api_call": 0.0,          # 免费版不按量计费
            "document": 0.0,
            "storage_per_gb": 0.0,
            "monthly_fee": 0.0,       # 月度订阅费
        },
    },
    "standard": {
        "label": "标准版",
        "description": "适合中小型团队日常使用",
        "max_api_keys": 10,
        "max_plugins": 20,
        "quotas": {
            "api_calls": {"limit": 50000, "period": "monthly"},
            "documents": {"limit": 5000, "period": "monthly"},
            "storage": {"limit": 5000, "period": "monthly"},         # 5000MB = 约5GB
            "knowledge_bases": {"limit": 20, "period": "yearly"},
            "team_members": {"limit": 20, "period": "yearly"},
        },
        "pricing": {
            "api_call": 0.002,        # 每次API调用0.002元
            "document": 0.05,         # 每次文档处理0.05元
            "storage_per_gb": 2.0,    # 每GB存储2元
            "monthly_fee": 299.0,     # 月度订阅费299元
        },
    },
    "professional": {
        "label": "专业版",
        "description": "适合大型团队和企业深度使用",
        "max_api_keys": 50,
        "max_plugins": 100,
        "quotas": {
            "api_calls": {"limit": 500000, "period": "monthly"},
            "documents": {"limit": 50000, "period": "monthly"},
            "storage": {"limit": 50000, "period": "monthly"},        # 50000MB = 约50GB
            "knowledge_bases": {"limit": 100, "period": "yearly"},
            "team_members": {"limit": 100, "period": "yearly"},
        },
        "pricing": {
            "api_call": 0.001,        # 单价更低，规模效应
            "document": 0.03,
            "storage_per_gb": 1.5,
            "monthly_fee": 999.0,
        },
    },
    "enterprise": {
        "label": "企业版",
        "description": "适合大型企业和集团定制化部署",
        "max_api_keys": -1,           # -1 表示无限制
        "max_plugins": -1,
        "quotas": {
            "api_calls": {"limit": -1, "period": "monthly"},
            "documents": {"limit": -1, "period": "monthly"},
            "storage": {"limit": -1, "period": "monthly"},
            "knowledge_bases": {"limit": -1, "period": "yearly"},
            "team_members": {"limit": -1, "period": "yearly"},
        },
        "pricing": {
            "api_call": 0.0005,       # 企业版最低单价
            "document": 0.02,
            "storage_per_gb": 1.0,
            "monthly_fee": 0.0,       # 企业版按需定制，不设固定月费
        },
    },
}


class TenantManager:
    """
    多租户SaaS管理器

    管理租户的完整生命周期：创建 -> 配置 -> 使用 -> 计费 -> 暂停/恢复 -> 删除
    """

    def create_tenant(
        self,
        name: str,
        code: str,
        tier: str = "free",
        contact_name: Optional[str] = None,
        contact_email: Optional[str] = None,
        contact_phone: Optional[str] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        创建租户

        Args:
            name: 租户名称
            code: 租户编码（唯一）
            tier: 租户层级
            contact_name: 联系人姓名
            contact_email: 联系人邮箱
            contact_phone: 联系人电话
            config: 租户配置

        Returns:
            创建结果
        """
        if tier not in TENANT_TIERS:
            return {"status": "error", "error": f"不支持的租户层级: {tier}"}

        try:
            from app.extensions import db
            from app.models.platform import Tenant
            existing = Tenant.query.filter_by(code=code).first()
            if existing:
                return {"status": "error", "error": f"租户编码已存在: {code}"}

            tier_config = TENANT_TIERS[tier]
            tenant = Tenant(
                name=name,
                code=code,
                tier=tier,
                status="active",
                contact_name=contact_name,
                contact_email=contact_email,
                contact_phone=contact_phone,
                config=json.dumps(config) if config else None,
                max_api_keys=tier_config["max_api_keys"],
                max_plugins=tier_config["max_plugins"],
            )

            db.session.add(tenant)
            db.session.flush()

            self._init_tenant_quotas(tenant.id, tier)

            db.session.commit()

            logger.info("Tenant created: %s (code=%s, tier=%s)", name, code, tier)
            return {
                "status": "success",
                "tenant_id": tenant.id,
                "message": f"租户 {name} 创建成功",
            }
        except Exception as e:
            db.session.rollback()
            logger.error("Tenant creation failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def _init_tenant_quotas(self, tenant_id: str, tier: str) -> None:
        """
        初始化租户配额

        根据租户层级设置默认配额限制，并为每个配额计算重置时间：
        - monthly配额：下月1号重置
        - yearly配额：明年同月1号重置
        注意：此方法在db.session.flush()之后调用，tenant_id已可用，
        但需要在外部方法中统一commit。

        Args:
            tenant_id: 租户ID
            tier: 租户层级（free/standard/professional/enterprise）
        """
        from app.extensions import db
        from app.models.platform import TenantQuota
        tier_config = TENANT_TIERS.get(tier, TENANT_TIERS["free"])

        now = datetime.now(timezone.utc)
        for quota_type, quota_def in tier_config["quotas"].items():
            period = quota_def["period"]
            limit = quota_def["limit"]

            reset_at = None
            if period == "monthly":
                next_month = now.month + 1 if now.month < 12 else 1
                next_year = now.year if now.month < 12 else now.year + 1
                reset_at = datetime(next_year, next_month, 1, tzinfo=timezone.utc)
            elif period == "yearly":
                reset_at = datetime(now.year + 1, now.month, 1, tzinfo=timezone.utc)

            quota = TenantQuota(
                tenant_id=tenant_id,
                quota_type=quota_type,
                quota_limit=limit,
                quota_used=0,
                period=period,
                reset_at=reset_at,
            )
            db.session.add(quota)

    def get_tenant(self, tenant_id: str) -> Optional[Dict[str, Any]]:
        """获取租户信息"""
        try:
            from app.models.platform import Tenant
            tenant = Tenant.query.get(tenant_id)
            if tenant:
                return tenant.to_dict()
            return None
        except Exception as e:
            logger.error("Failed to get tenant: %s", str(e))
            return None

    def get_tenant_by_code(self, code: str) -> Optional[Dict[str, Any]]:
        """根据编码获取租户"""
        try:
            from app.models.platform import Tenant
            tenant = Tenant.query.filter_by(code=code).first()
            if tenant:
                return tenant.to_dict()
            return None
        except Exception as e:
            logger.error("Failed to get tenant by code: %s", str(e))
            return None

    def list_tenants(
        self,
        status: Optional[str] = None,
        tier: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """
        列出租户

        Args:
            status: 状态过滤
            tier: 层级过滤
            page: 页码
            page_size: 每页数量

        Returns:
            租户列表
        """
        try:
            from app.models.platform import Tenant
            query = Tenant.query

            if status:
                query = query.filter_by(status=status)
            if tier:
                query = query.filter_by(tier=tier)

            total = query.count()
            tenants = query.order_by(Tenant.created_at.desc()).offset(
                (page - 1) * page_size
            ).limit(page_size).all()

            return {
                "status": "success",
                "total": total,
                "page": page,
                "page_size": page_size,
                "tenants": [t.to_dict() for t in tenants],
            }
        except Exception as e:
            logger.error("Failed to list tenants: %s", str(e))
            return {"status": "error", "error": str(e), "tenants": [], "total": 0}

    def update_tenant(
        self,
        tenant_id: str,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        更新租户信息

        Args:
            tenant_id: 租户ID
            **kwargs: 更新字段

        Returns:
            更新结果
        """
        try:
            from app.extensions import db
            from app.models.platform import Tenant
            tenant = Tenant.query.get(tenant_id)
            if not tenant:
                return {"status": "error", "error": "租户不存在"}

            updatable_fields = [
                "name", "contact_name", "contact_email", "contact_phone",
                "config", "max_api_keys", "max_plugins", "expires_at",
            ]
            for field in updatable_fields:
                if field in kwargs:
                    value = kwargs[field]
                    if field == "config" and isinstance(value, dict):
                        value = json.dumps(value)
                    setattr(tenant, field, value)

            if "tier" in kwargs and kwargs["tier"] != tenant.tier:
                new_tier = kwargs["tier"]
                if new_tier not in TENANT_TIERS:
                    return {"status": "error", "error": f"不支持的租户层级: {new_tier}"}
                self._upgrade_tenant_tier(tenant, new_tier)

            db.session.commit()

            return {"status": "success", "tenant_id": tenant_id}
        except Exception as e:
            db.session.rollback()
            logger.error("Tenant update failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def _upgrade_tenant_tier(self, tenant, new_tier: str) -> None:
        """
        升级租户层级

        更新租户层级和对应的配额限制。仅更新配额上限，不重置已使用量。
        升级后配额上限变大，已使用量保持不变，租户立即可用更多资源。

        Args:
            tenant: 租户ORM对象（非ID）
            new_tier: 新层级（free/standard/professional/enterprise）
        """
        tier_config = TENANT_TIERS[new_tier]
        tenant.tier = new_tier
        tenant.max_api_keys = tier_config["max_api_keys"]
        tenant.max_plugins = tier_config["max_plugins"]

        from app.models.platform import TenantQuota
        quotas = TenantQuota.query.filter_by(tenant_id=tenant.id).all()
        for quota in quotas:
            if quota.quota_type in tier_config["quotas"]:
                new_limit = tier_config["quotas"][quota.quota_type]["limit"]
                quota.quota_limit = new_limit

    def suspend_tenant(self, tenant_id: str, reason: Optional[str] = None) -> Dict[str, Any]:
        """暂停租户"""
        try:
            from app.extensions import db
            from app.models.platform import Tenant
            tenant = Tenant.query.get(tenant_id)
            if not tenant:
                return {"status": "error", "error": "租户不存在"}

            tenant.status = "suspended"
            db.session.commit()

            logger.info("Tenant suspended: %s, reason: %s", tenant_id, reason)
            return {"status": "success", "message": "租户已暂停"}
        except Exception as e:
            db.session.rollback()
            logger.error("Tenant suspend failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def resume_tenant(self, tenant_id: str) -> Dict[str, Any]:
        """恢复租户"""
        try:
            from app.extensions import db
            from app.models.platform import Tenant
            tenant = Tenant.query.get(tenant_id)
            if not tenant:
                return {"status": "error", "error": "租户不存在"}

            tenant.status = "active"
            db.session.commit()

            logger.info("Tenant resumed: %s", tenant_id)
            return {"status": "success", "message": "租户已恢复"}
        except Exception as e:
            db.session.rollback()
            logger.error("Tenant resume failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def get_tenant_quotas(self, tenant_id: str) -> Dict[str, Any]:
        """获取租户配额使用情况"""
        try:
            from app.models.platform import TenantQuota
            quotas = TenantQuota.query.filter_by(tenant_id=tenant_id).all()

            return {
                "status": "success",
                "tenant_id": tenant_id,
                "quotas": [q.to_dict() for q in quotas],
            }
        except Exception as e:
            logger.error("Failed to get tenant quotas: %s", str(e))
            return {"status": "error", "error": str(e), "quotas": []}

    def reset_monthly_quotas(self, tenant_id: Optional[str] = None) -> Dict[str, Any]:
        """
        重置月度配额

        Args:
            tenant_id: 租户ID，为None时重置所有租户

        Returns:
            重置结果
        """
        try:
            from app.extensions import db
            from app.models.platform import TenantQuota
            query = TenantQuota.query.filter_by(period="monthly")
            if tenant_id:
                query = query.filter_by(tenant_id=tenant_id)

            quotas = query.all()
            reset_count = 0
            for quota in quotas:
                quota.quota_used = 0
                now = datetime.now(timezone.utc)
                next_month = now.month + 1 if now.month < 12 else 1
                next_year = now.year if now.month < 12 else now.year + 1
                quota.reset_at = datetime(next_year, next_month, 1, tzinfo=timezone.utc)
                reset_count += 1

            db.session.commit()

            logger.info("Monthly quotas reset: %d quotas", reset_count)
            return {"status": "success", "reset_count": reset_count}
        except Exception as e:
            db.session.rollback()
            logger.error("Quota reset failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def record_billing(
        self,
        tenant_id: str,
        billing_type: str,
        quantity: int,
        description: Optional[str] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        记录租户计费

        根据计费类型和数量记录计费，并同步扣减对应配额的已使用量。

        Args:
            tenant_id: 租户ID
            billing_type: 计费类型（api_call/document/storage）
            quantity: 数量
            description: 描述
            **kwargs: 额外参数（如tier）

        Returns:
            计费记录结果
        """
        try:
            from app.extensions import db
            from app.models.platform import BillingRecord, TenantQuota

            # 根据计费类型确定单价
            tier = kwargs.get("tier", "free")
            pricing = TENANT_TIERS.get(tier, TENANT_TIERS["free"])["pricing"]
            unit_price = pricing.get(billing_type, 0.0)

            # 计算总金额 = 单价 x 数量
            total_amount = unit_price * quantity

            # 创建计费记录
            billing = BillingRecord(
                tenant_id=tenant_id,
                billing_type=billing_type,
                quantity=quantity,
                unit_price=unit_price,
                total_amount=total_amount,
                description=description,
            )
            db.session.add(billing)

            # 同步扣减对应配额的已使用量
            quota_type_map = {
                "api_call": "api_calls",
                "document": "documents",
                "storage": "storage",
            }
            quota_type = quota_type_map.get(billing_type)
            if quota_type:
                quota = TenantQuota.query.filter_by(
                    tenant_id=tenant_id,
                    quota_type=quota_type,
                ).first()
                if quota:
                    quota.quota_used += quantity

            db.session.commit()

            logger.info(
                "Billing recorded: tenant=%s, type=%s, qty=%d, amount=%.4f",
                tenant_id, billing_type, quantity, total_amount,
            )
            return {
                "status": "success",
                "billing_id": billing.id,
                "total_amount": total_amount,
            }
        except Exception as e:
            db.session.rollback()
            logger.error("Billing record failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def generate_billing(
        self,
        tenant_id: str,
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        生成租户账单

        基于租户层级定价和实际使用量生成账单明细。
        账单包含两部分：
        1. 订阅费：固定月费（免费版和企业版无月费）
        2. 按量计费：根据各配额维度的实际使用量 x 单价计算

        默认计费周期为当月1号到下月1号。

        Args:
            tenant_id: 租户ID
            period_start: 计费周期开始时间，默认当月1号
            period_end: 计费周期结束时间，默认下月1号

        Returns:
            账单生成结果，包含total_amount（总金额）和records（明细列表）
        """
        try:
            from app.extensions import db
            from app.models.platform import Tenant, TenantQuota, BillingRecord
            tenant = Tenant.query.get(tenant_id)
            if not tenant:
                return {"status": "error", "error": "租户不存在"}

            tier_config = TENANT_TIERS.get(tenant.tier, TENANT_TIERS["free"])
            pricing = tier_config["pricing"]

            now = datetime.now(timezone.utc)
            if not period_start:
                period_start = datetime(now.year, now.month, 1, tzinfo=timezone.utc)
            if not period_end:
                if now.month == 12:
                    period_end = datetime(now.year + 1, 1, 1, tzinfo=timezone.utc)
                else:
                    period_end = datetime(now.year, now.month + 1, 1, tzinfo=timezone.utc)

            quotas = TenantQuota.query.filter_by(tenant_id=tenant_id).all()
            records = []
            total_amount = 0.0

            # 订阅费
            monthly_fee = pricing.get("monthly_fee", 0)
            if monthly_fee > 0:
                record = BillingRecord(
                    tenant_id=tenant_id,
                    billing_type="subscription",
                    description=f"{tier_config['label']}月度订阅费",
                    quantity=1,
                    unit_price=monthly_fee,
                    total_amount=monthly_fee,
                    period_start=period_start,
                    period_end=period_end,
                    status="pending",
                )
                db.session.add(record)
                records.append(record)
                total_amount += monthly_fee

            # 按量计费
            for quota in quotas:
                if quota.quota_type == "api_calls" and quota.quota_used > 0:
                    unit_price = pricing.get("api_call", 0)
                    amount = round(quota.quota_used * unit_price, 2)
                    if amount > 0:
                        record = BillingRecord(
                            tenant_id=tenant_id,
                            billing_type="api_call",
                            description=f"API调用 {quota.quota_used} 次",
                            quantity=quota.quota_used,
                            unit_price=unit_price,
                            total_amount=amount,
                            period_start=period_start,
                            period_end=period_end,
                            status="pending",
                        )
                        db.session.add(record)
                        records.append(record)
                        total_amount += amount

                elif quota.quota_type == "documents" and quota.quota_used > 0:
                    unit_price = pricing.get("document", 0)
                    amount = round(quota.quota_used * unit_price, 2)
                    if amount > 0:
                        record = BillingRecord(
                            tenant_id=tenant_id,
                            billing_type="document",
                            description=f"文档处理 {quota.quota_used} 份",
                            quantity=quota.quota_used,
                            unit_price=unit_price,
                            total_amount=amount,
                            period_start=period_start,
                            period_end=period_end,
                            status="pending",
                        )
                        db.session.add(record)
                        records.append(record)
                        total_amount += amount

                elif quota.quota_type == "storage" and quota.quota_used > 0:
                    unit_price = pricing.get("storage_per_gb", 0)
                    gb_used = quota.quota_used / 1024.0
                    amount = round(gb_used * unit_price, 2)
                    if amount > 0:
                        record = BillingRecord(
                            tenant_id=tenant_id,
                            billing_type="storage",
                            description=f"存储空间 {gb_used:.2f} GB",
                            quantity=quota.quota_used,
                            unit_price=unit_price,
                            total_amount=amount,
                            period_start=period_start,
                            period_end=period_end,
                            status="pending",
                        )
                        db.session.add(record)
                        records.append(record)
                        total_amount += amount

            db.session.commit()

            logger.info("Billing generated for tenant %s: %.2f CNY", tenant_id, total_amount)
            return {
                "status": "success",
                "tenant_id": tenant_id,
                "period_start": period_start.isoformat(),
                "period_end": period_end.isoformat(),
                "total_amount": round(total_amount, 2),
                "currency": "CNY",
                "record_count": len(records),
            }
        except Exception as e:
            db.session.rollback()
            logger.error("Billing generation failed: %s", str(e))
            return {"status": "error", "error": str(e)}

    def get_billing_history(
        self,
        tenant_id: str,
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """获取租户账单历史"""
        try:
            from app.models.platform import BillingRecord
            query = BillingRecord.query.filter_by(tenant_id=tenant_id)
            total = query.count()
            records = query.order_by(BillingRecord.created_at.desc()).offset(
                (page - 1) * page_size
            ).limit(page_size).all()

            return {
                "status": "success",
                "total": total,
                "page": page,
                "page_size": page_size,
                "records": [r.to_dict() for r in records],
            }
        except Exception as e:
            logger.error("Failed to get billing history: %s", str(e))
            return {"status": "error", "error": str(e), "records": [], "total": 0}

    def get_tier_info(self) -> Dict[str, Any]:
        """获取所有租户层级信息"""
        return {
            "status": "success",
            "tiers": {
                tier: {
                    "label": config["label"],
                    "description": config["description"],
                    "max_api_keys": config["max_api_keys"],
                    "max_plugins": config["max_plugins"],
                    "quotas": config["quotas"],
                    "pricing": config["pricing"],
                }
                for tier, config in TENANT_TIERS.items()
            },
        }
