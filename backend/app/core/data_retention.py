"""
数据保留策略管理 - 管理各类数据的保留期限

保留策略：
- user_queries: 365天
- qa_conversations: 365天
- llm_audit_logs: 90天
- document_chunks: None (随知识库生命周期)
- agent_traces: 180天
"""

import time
from typing import Any, Dict, Optional

from app.utils.logger import logger


class DataRetentionManager:
    """数据保留策略管理器"""

    RETENTION_POLICIES: Dict[str, Optional[int]] = {
        "user_queries": 365,
        "qa_conversations": 365,
        "llm_audit_logs": 90,
        "document_chunks": None,
        "agent_traces": 180,
        "user_feedback": 730,
        "session_data": 30,
    }

    def __init__(self):
        self.RETENTION_POLICIES = dict(self.__class__.RETENTION_POLICIES)

    def preview_cleanup(self) -> Dict[str, int]:
        """预览即将清理的数据量"""
        result = {}
        for data_type, retention_days in self.RETENTION_POLICIES.items():
            if retention_days is None:
                result[data_type] = 0
                continue
            cutoff = time.time() - (retention_days * 86400)
            result[data_type] = self._count_expired_records(data_type, cutoff)
        return result

    def enforce_retention(self) -> Dict[str, int]:
        """执行数据保留策略，删除过期数据"""
        result = {}
        for data_type, retention_days in self.RETENTION_POLICIES.items():
            if retention_days is None:
                result[data_type] = 0
                continue
            cutoff = time.time() - (retention_days * 86400)
            deleted = self._delete_expired_records(data_type, cutoff)
            result[data_type] = deleted
            if deleted > 0:
                logger.info("Retention enforced: %s, deleted %d records older than %d days",
                            data_type, deleted, retention_days)
        return result

    def update_policy(self, data_type: str, retention_days: Optional[int]) -> None:
        """更新保留策略"""
        self.RETENTION_POLICIES[data_type] = retention_days
        logger.info("Retention policy updated: %s = %s days", data_type, retention_days)

    def _count_expired_records(self, data_type: str, cutoff: float) -> int:
        """统计指定数据类型中过期的记录数"""
        try:
            from app.extensions import db

            model_map = {
                "user_queries": ("app.models.query_log", "QueryLog", "created_at"),
                "qa_conversations": ("app.models.conversation", "Conversation", "created_at"),
                "llm_audit_logs": ("app.models.llm_audit", "LLMAuditLog", "timestamp"),
                "agent_traces": ("app.models.agent_trace", "AgentTrace", "created_at"),
                "user_feedback": ("app.models.feedback", "Feedback", "created_at"),
                "session_data": ("app.models.session", "Session", "created_at"),
            }

            if data_type not in model_map:
                return 0

            module_path, class_name, time_field = model_map[data_type]
            try:
                import importlib
                module = importlib.import_module(module_path)
                model_cls = getattr(module, class_name)
            except (ImportError, AttributeError):
                return 0

            from datetime import datetime
            cutoff_dt = datetime.fromtimestamp(cutoff)
            count = db.session.query(model_cls).filter(
                getattr(model_cls, time_field) < cutoff_dt
            ).count()
            return count
        except Exception as e:
            logger.warning("Failed to count expired records for %s: %s", data_type, str(e))
            return 0

    def _delete_expired_records(self, data_type: str, cutoff: float) -> int:
        """删除指定数据类型中的过期记录"""
        try:
            from app.extensions import db

            model_map = {
                "user_queries": ("app.models.query_log", "QueryLog", "created_at"),
                "qa_conversations": ("app.models.conversation", "Conversation", "created_at"),
                "llm_audit_logs": ("app.models.llm_audit", "LLMAuditLog", "timestamp"),
                "agent_traces": ("app.models.agent_trace", "AgentTrace", "created_at"),
                "user_feedback": ("app.models.feedback", "Feedback", "created_at"),
                "session_data": ("app.models.session", "Session", "created_at"),
            }

            if data_type not in model_map:
                return 0

            module_path, class_name, time_field = model_map[data_type]
            try:
                import importlib
                module = importlib.import_module(module_path)
                model_cls = getattr(module, class_name)
            except (ImportError, AttributeError):
                return 0

            from datetime import datetime
            cutoff_dt = datetime.fromtimestamp(cutoff)
            deleted = db.session.query(model_cls).filter(
                getattr(model_cls, time_field) < cutoff_dt
            ).delete(synchronize_session=False)
            db.session.commit()
            return deleted
        except Exception as e:
            logger.warning("Failed to delete expired records for %s: %s", data_type, str(e))
            try:
                db.session.rollback()
            except Exception:
                pass
            return 0
