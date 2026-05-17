"""
审计日志服务模块

本模块负责记录和查询系统操作审计日志，确保操作可追溯。

设计原则：
1. 异步写入：审计日志不影响主业务流程性能
2. 不可篡改：审计日志仅支持写入和查询，不支持修改和删除
3. 完整上下文：记录操作者、目标资源、操作结果、客户端信息
4. 敏感过滤：详情中自动过滤密码、Token等敏感信息

审计分类：
- auth: 登录、登出、登录失败、Token刷新、注册
- user: 创建、更新、删除、修改密码、重置密码、启停账户
- knowledge_base: 创建、更新、删除、重建索引
- document: 上传、删除、解析、索引
- system: 配置变更、服务启停
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.extensions import db
from app.models.audit_log import AuditLog
from app.utils.logger import logger


class AuditService:
    """
    审计日志服务 - 记录和查询系统操作审计日志

    设计原则：
    1. 异步写入：审计日志不影响主业务流程性能
    2. 不可篡改：审计日志仅支持写入和查询，不支持修改和删除
    3. 完整上下文：记录操作者、目标资源、操作结果、客户端信息
    4. 敏感过滤：详情中自动过滤密码、Token等敏感信息
    """

    ACTION_CATEGORIES = {
        "auth": ["login", "logout", "login_failed", "token_refresh", "register"],
        "user": ["create", "update", "delete", "change_password", "reset_password", "toggle_active"],
        "knowledge_base": ["create", "update", "delete", "rebuild_index"],
        "document": ["upload", "delete", "parse", "index"],
        "system": ["config_change", "service_start", "service_stop"],
    }

    @classmethod
    def log(
        cls,
        action: str,
        resource_type: str,
        user_id: Optional[str] = None,
        username: Optional[str] = None,
        resource_id: Optional[str] = None,
        detail: Optional[Dict[str, Any]] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        status: str = "success",
        error_message: Optional[str] = None,
    ) -> Optional[AuditLog]:
        """
        记录审计日志

        Args:
            action: 操作类型（login/create/update/delete等）
            resource_type: 资源类型（user/knowledge_base/document等）
            user_id: 操作者用户ID
            username: 操作者用户名
            resource_id: 目标资源ID
            detail: 操作详情字典
            ip_address: 客户端IP地址
            user_agent: 客户端User-Agent
            status: 操作状态（success/failed）
            error_message: 错误信息（仅失败时记录）

        Returns:
            创建的AuditLog对象，失败时返回None
        """
        try:
            from app.security.sensitive_filter import SensitiveDataFilter

            filtered_detail = None
            if detail:
                filtered_detail = json.dumps(
                    SensitiveDataFilter.filter_dict(detail), ensure_ascii=False
                )

            audit_log = AuditLog(
                id=str(uuid.uuid4()),
                timestamp=datetime.now(timezone.utc),
                user_id=user_id,
                username=username,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                detail=filtered_detail,
                ip_address=ip_address,
                user_agent=user_agent[:500] if user_agent else None,
                status=status,
                error_message=error_message,
            )
            db.session.add(audit_log)
            db.session.commit()

            logger.info(
                "Audit: action=%s resource=%s/%s user=%s status=%s",
                action, resource_type, resource_id, username or user_id, status,
            )
            return audit_log

        except Exception as e:
            logger.error("Failed to write audit log: %s", str(e))
            try:
                db.session.rollback()
            except Exception:
                pass
            return None

    @classmethod
    def query(
        cls,
        user_id: Optional[str] = None,
        action: Optional[str] = None,
        resource_type: Optional[str] = None,
        status: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> Dict[str, Any]:
        """
        查询审计日志

        支持多维度筛选和分页查询。
        """
        query = AuditLog.query

        if user_id:
            query = query.filter(AuditLog.user_id == user_id)
        if action:
            query = query.filter(AuditLog.action == action)
        if resource_type:
            query = query.filter(AuditLog.resource_type == resource_type)
        if status:
            query = query.filter(AuditLog.status == status)
        if start_time:
            query = query.filter(AuditLog.timestamp >= start_time)
        if end_time:
            query = query.filter(AuditLog.timestamp <= end_time)

        query = query.order_by(AuditLog.timestamp.desc())
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)

        return {
            "logs": [log.to_dict() for log in pagination.items],
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
        }

    @classmethod
    def get_user_recent_actions(cls, user_id: str, limit: int = 10) -> list:
        return [
            log.to_dict()
            for log in AuditLog.query.filter_by(user_id=user_id)
            .order_by(AuditLog.timestamp.desc())
            .limit(limit)
            .all()
        ]

    @classmethod
    def get_action_stats(cls, days: int = 7) -> Dict[str, Any]:
        """
        获取操作统计 - 按操作类型和资源类型分组统计

        用于监控页面展示操作趋势
        """
        from sqlalchemy import func

        since = datetime.now(timezone.utc) - __import__("datetime").timedelta(days=days)

        action_stats = (
            db.session.query(AuditLog.action, func.count(AuditLog.id))
            .filter(AuditLog.timestamp >= since)
            .group_by(AuditLog.action)
            .all()
        )

        resource_stats = (
            db.session.query(AuditLog.resource_type, func.count(AuditLog.id))
            .filter(AuditLog.timestamp >= since)
            .group_by(AuditLog.resource_type)
            .all()
        )

        status_stats = (
            db.session.query(AuditLog.status, func.count(AuditLog.id))
            .filter(AuditLog.timestamp >= since)
            .group_by(AuditLog.status)
            .all()
        )

        daily_stats = (
            db.session.query(
                func.date(AuditLog.timestamp), func.count(AuditLog.id)
            )
            .filter(AuditLog.timestamp >= since)
            .group_by(func.date(AuditLog.timestamp))
            .order_by(func.date(AuditLog.timestamp))
            .all()
        )

        return {
            "by_action": {action: count for action, count in action_stats},
            "by_resource": {resource: count for resource, count in resource_stats},
            "by_status": {status: count for status, count in status_stats},
            "daily": [
                {"date": str(date), "count": count}
                for date, count in daily_stats
            ],
        }
