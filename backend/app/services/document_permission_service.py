"""
文档权限管理服务

实现内容级文档权限管理，支持：
1. 文档级权限授予/撤销/修改
2. 内容级权限控制（按页面/段落/区域）
3. 动态权限（临时授权+自动过期）
4. 权限变更审计（100%覆盖）
5. 权限继承与冲突解决
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, desc

from app.extensions import db
from app.models.document_permission import DocumentPermission, PermissionChangeLog
from app.services.audit_service import AuditService
from app.utils.logger import logger


PERMISSION_LEVELS = {"deny": 0, "read": 1, "comment": 2, "edit": 3, "admin": 4}
VALID_PERMISSIONS = list(PERMISSION_LEVELS.keys())
VALID_SCOPES = ["document", "content"]


class DocumentPermissionService:
    """
    文档权限管理服务

    权限层级：
    - deny(0): 禁止访问
    - read(1): 只读
    - comment(2): 可评论
    - edit(3): 可编辑
    - admin(4): 管理权限

    权限范围：
    - document: 文档级权限
    - content: 内容级权限（需指定content_selector）
    """

    @classmethod
    def grant_permission(
        cls,
        document_id: str,
        user_id: str,
        permission: str,
        granted_by: str,
        scope: str = "document",
        content_selector: Optional[str] = None,
        expires_at: Optional[datetime] = None,
        reason: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        授予文档权限

        Args:
            document_id: 文档ID
            user_id: 被授权用户ID
            permission: 权限级别
            granted_by: 授权人ID
            scope: 权限范围(document/content)
            content_selector: 内容选择器(scope=content时必填)
            expires_at: 过期时间(动态权限)
            reason: 授权原因
            ip_address: 操作IP地址

        Returns:
            授权结果
        """
        if permission not in VALID_PERMISSIONS:
            logger.warning("Invalid permission: %s", permission)
            return None

        if scope not in VALID_SCOPES:
            logger.warning("Invalid scope: %s", scope)
            return None

        if scope == "content" and not content_selector:
            logger.warning("content_selector required for content scope")
            return None

        existing = DocumentPermission.query.filter_by(
            document_id=document_id,
            user_id=user_id,
            scope=scope,
            content_selector=content_selector,
        ).first()

        old_permission = None
        change_type = "grant"

        if existing:
            old_permission = existing.permission
            if old_permission == permission and existing.expires_at == expires_at:
                return existing.to_dict()

            existing.permission = permission
            existing.granted_by = granted_by
            existing.granted_at = datetime.now(timezone.utc)
            existing.expires_at = expires_at
            existing.is_active = True
            existing.updated_at = datetime.now(timezone.utc)
            change_type = "modify"
        else:
            existing = DocumentPermission(
                id=str(uuid.uuid4()),
                document_id=document_id,
                user_id=user_id,
                permission=permission,
                scope=scope,
                content_selector=content_selector,
                granted_by=granted_by,
                granted_at=datetime.now(timezone.utc),
                expires_at=expires_at,
                is_active=True,
            )
            db.session.add(existing)

        cls._log_permission_change(
            document_id=document_id,
            target_user_id=user_id,
            operated_by=granted_by,
            change_type=change_type,
            old_permission=old_permission,
            new_permission=permission,
            scope=scope,
            content_selector=content_selector,
            reason=reason,
            ip_address=ip_address,
        )

        db.session.commit()

        logger.info(
            "Document permission %s: doc=%s user=%s perm=%s scope=%s by=%s",
            change_type, document_id, user_id, permission, scope, granted_by,
        )

        return existing.to_dict()

    @classmethod
    def revoke_permission(
        cls,
        document_id: str,
        user_id: str,
        revoked_by: str,
        scope: str = "document",
        content_selector: Optional[str] = None,
        reason: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> bool:
        """撤销文档权限"""
        perm = DocumentPermission.query.filter_by(
            document_id=document_id,
            user_id=user_id,
            scope=scope,
            content_selector=content_selector,
        ).first()

        if perm is None:
            return False

        old_permission = perm.permission

        perm.is_active = False
        perm.updated_at = datetime.now(timezone.utc)

        cls._log_permission_change(
            document_id=document_id,
            target_user_id=user_id,
            operated_by=revoked_by,
            change_type="revoke",
            old_permission=old_permission,
            new_permission="deny",
            scope=scope,
            content_selector=content_selector,
            reason=reason,
            ip_address=ip_address,
        )

        db.session.commit()

        logger.info(
            "Document permission revoked: doc=%s user=%s by=%s",
            document_id, user_id, revoked_by,
        )

        return True

    @classmethod
    def check_permission(
        cls,
        document_id: str,
        user_id: str,
        required_permission: str = "read",
        content_selector: Optional[str] = None,
    ) -> bool:
        """
        检查用户对文档的权限

        权限判断逻辑：
        1. 先检查内容级权限（如果有content_selector）
        2. 再检查文档级权限
        3. 内容级权限优先于文档级权限
        4. 过期权限视为deny
        """
        required_level = PERMISSION_LEVELS.get(required_permission, 0)

        if content_selector:
            content_perm = DocumentPermission.query.filter_by(
                document_id=document_id,
                user_id=user_id,
                scope="content",
                content_selector=content_selector,
                is_active=True,
            ).first()

            if content_perm:
                effective = content_perm.effective_permission
                if PERMISSION_LEVELS.get(effective, 0) >= required_level:
                    return True
                if effective == "deny":
                    return False

        doc_perm = DocumentPermission.query.filter_by(
            document_id=document_id,
            user_id=user_id,
            scope="document",
            is_active=True,
        ).first()

        if doc_perm:
            effective = doc_perm.effective_permission
            return PERMISSION_LEVELS.get(effective, 0) >= required_level

        return False

    @classmethod
    def get_user_permissions(cls, document_id: str, user_id: str) -> Dict[str, Any]:
        """获取用户对文档的所有权限"""
        doc_perm = DocumentPermission.query.filter_by(
            document_id=document_id,
            user_id=user_id,
            scope="document",
            is_active=True,
        ).first()

        content_perms = DocumentPermission.query.filter_by(
            document_id=document_id,
            user_id=user_id,
            scope="content",
            is_active=True,
        ).all()

        effective_doc_permission = "deny"
        if doc_perm:
            effective_doc_permission = doc_perm.effective_permission

        content_permission_map = {}
        for cp in content_perms:
            effective = cp.effective_permission
            content_permission_map[cp.content_selector] = {
                "permission": effective,
                "expires_at": cp.expires_at.isoformat() if cp.expires_at else None,
                "is_expired": cp.is_expired,
            }

        return {
            "document_id": document_id,
            "user_id": user_id,
            "document_permission": effective_doc_permission,
            "content_permissions": content_permission_map,
        }

    @classmethod
    def list_document_permissions(
        cls,
        document_id: str,
        scope: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """列出文档的所有权限"""
        query = DocumentPermission.query.filter_by(document_id=document_id, is_active=True)
        if scope:
            query = query.filter_by(scope=scope)
        perms = query.all()
        return [p.to_dict() for p in perms]

    @classmethod
    def grant_temporary_permission(
        cls,
        document_id: str,
        user_id: str,
        permission: str,
        granted_by: str,
        duration_hours: int = 24,
        scope: str = "document",
        content_selector: Optional[str] = None,
        reason: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """授予临时权限（动态权限）"""
        from datetime import timedelta

        expires_at = datetime.now(timezone.utc) + timedelta(hours=duration_hours)

        return cls.grant_permission(
            document_id=document_id,
            user_id=user_id,
            permission=permission,
            granted_by=granted_by,
            scope=scope,
            content_selector=content_selector,
            expires_at=expires_at,
            reason=reason or f"临时授权，有效期{duration_hours}小时",
            ip_address=ip_address,
        )

    @classmethod
    def cleanup_expired_permissions(cls) -> int:
        """清理已过期的权限"""
        now = datetime.now(timezone.utc)

        expired_perms = DocumentPermission.query.filter(
            and_(
                DocumentPermission.expires_at.isnot(None),
                DocumentPermission.expires_at < now,
                DocumentPermission.is_active == True,
            )
        ).all()

        count = 0
        for perm in expired_perms:
            perm.is_active = False
            perm.updated_at = now

            cls._log_permission_change(
                document_id=perm.document_id,
                target_user_id=perm.user_id,
                operated_by="system",
                change_type="expire",
                old_permission=perm.permission,
                new_permission="deny",
                scope=perm.scope,
                content_selector=perm.content_selector,
                reason="权限已过期，系统自动撤销",
            )
            count += 1

        if count > 0:
            db.session.commit()
            logger.info("Cleaned up %d expired permissions", count)

        return count

    @classmethod
    def get_permission_change_logs(
        cls,
        document_id: Optional[str] = None,
        user_id: Optional[str] = None,
        change_type: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> Dict[str, Any]:
        """查询权限变更日志"""
        query = PermissionChangeLog.query

        if document_id:
            query = query.filter_by(document_id=document_id)
        if user_id:
            query = query.filter_by(target_user_id=user_id)
        if change_type:
            query = query.filter_by(change_type=change_type)

        query = query.order_by(desc(PermissionChangeLog.created_at))
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)

        return {
            "logs": [log.to_dict() for log in pagination.items],
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
        }

    @classmethod
    def _log_permission_change(
        cls,
        document_id: str,
        target_user_id: str,
        operated_by: str,
        change_type: str,
        old_permission: Optional[str] = None,
        new_permission: Optional[str] = None,
        scope: str = "document",
        content_selector: Optional[str] = None,
        reason: Optional[str] = None,
        ip_address: Optional[str] = None,
    ):
        """记录权限变更日志"""
        log = PermissionChangeLog(
            id=str(uuid.uuid4()),
            document_id=document_id,
            target_user_id=target_user_id,
            operated_by=operated_by,
            change_type=change_type,
            old_permission=old_permission,
            new_permission=new_permission,
            scope=scope,
            content_selector=content_selector,
            reason=reason,
            ip_address=ip_address,
        )
        db.session.add(log)

        AuditService.log(
            action=f"permission_{change_type}",
            resource_type="document_permission",
            resource_id=document_id,
            detail={
                "target_user_id": target_user_id,
                "old_permission": old_permission,
                "new_permission": new_permission,
                "scope": scope,
                "content_selector": content_selector,
                "reason": reason,
            },
        )
