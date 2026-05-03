"""
用户数据删除服务 - GDPR被遗忘权实现

功能：
1. 创建删除请求（含冷静期）
2. 冷静期内可取消
3. 执行数据删除
4. 导出用户数据
"""

import os
import time
import uuid
import zipfile
import json
from typing import Any, Dict, List, Optional

from app.utils.logger import logger


class UserDataDeletionService:
    """用户数据删除服务"""

    COOLING_PERIOD_DAYS = 30

    def __init__(self):
        self._requests: Dict[str, Dict[str, Any]] = {}

    def request_deletion(self, user_id: str, scope: str = "all") -> str:
        """创建删除请求"""
        request_id = f"del_{uuid.uuid4().hex[:12]}"
        self._requests[request_id] = {
            "id": request_id,
            "user_id": user_id,
            "scope": scope,
            "status": "requested",
            "cooling_period_days": self.COOLING_PERIOD_DAYS,
            "created_at": time.time(),
        }
        logger.info("Deletion request created: %s for user %s, scope=%s", request_id, user_id, scope)
        return request_id

    def get_deletion_status(self, request_id: str) -> Dict[str, Any]:
        """获取删除请求状态"""
        return self._requests.get(request_id, {
            "status": "not_found",
            "scope": "",
            "cooling_period_days": 0,
        })

    def cancel_deletion(self, request_id: str) -> bool:
        """取消删除请求"""
        request = self._requests.get(request_id)
        if request is None:
            return False

        if request["status"] == "requested":
            request["status"] = "cancelled"
            return True

        return False

    def execute_deletion(self, request_id: str) -> Dict[str, Any]:
        """执行数据删除"""
        request = self._requests.get(request_id)
        if request is None:
            return {"error": "Request not found"}

        if request["status"] != "requested":
            return {"error": f"Request status is {request['status']}, cannot execute"}

        user_id = request["user_id"]
        scope = request["scope"]

        result = {
            "total_deleted": 0,
            "queries_deleted": 0,
            "conversations_deleted": 0,
            "feedback_deleted": 0,
            "sessions_deleted": 0,
            "audit_logs_deleted": 0,
        }

        try:
            from app.extensions import db

            if scope in ("all", "queries"):
                result["queries_deleted"] = self._delete_user_queries(db, user_id)

            if scope in ("all", "conversations"):
                result["conversations_deleted"] = self._delete_user_conversations(db, user_id)

            if scope in ("all", "feedback"):
                result["feedback_deleted"] = self._delete_user_feedback(db, user_id)

            if scope in ("all", "sessions"):
                result["sessions_deleted"] = self._delete_user_sessions(db, user_id)

            if scope in ("all", "audit_logs"):
                result["audit_logs_deleted"] = self._delete_user_audit_logs(db, user_id)

            result["total_deleted"] = sum([
                result["queries_deleted"],
                result["conversations_deleted"],
                result["feedback_deleted"],
                result["sessions_deleted"],
                result["audit_logs_deleted"],
            ])

            db.session.commit()
            request["status"] = "completed"
            request["completed_at"] = time.time()

            logger.info("User data deletion completed: request=%s, user=%s, total_deleted=%d",
                        request_id, user_id, result["total_deleted"])

        except Exception as e:
            logger.error("User data deletion failed: request=%s, error=%s", request_id, str(e))
            try:
                db.session.rollback()
            except Exception:
                pass
            request["status"] = "failed"
            request["error"] = str(e)
            result["error"] = str(e)

        return result

    def export_user_data(self, user_id: str) -> str:
        """导出用户数据"""
        export_dir = "/tmp/user_exports"
        os.makedirs(export_dir, exist_ok=True)

        export_path = os.path.join(export_dir, f"user_{user_id}_data.zip")
        export_data: Dict[str, Any] = {
            "metadata": {
                "user_id": user_id,
                "export_time": time.time(),
                "data_types": ["queries", "conversations", "feedback"],
            },
        }

        try:
            from app.extensions import db

            queries = self._export_user_queries(db, user_id)
            if queries:
                export_data["queries"] = queries

            conversations = self._export_user_conversations(db, user_id)
            if conversations:
                export_data["conversations"] = conversations

            feedback = self._export_user_feedback(db, user_id)
            if feedback:
                export_data["feedback"] = feedback

        except Exception as e:
            logger.warning("User data export partial failure: %s", str(e))

        with zipfile.ZipFile(export_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for data_type, data in export_data.items():
                zf.writestr(
                    f"{data_type}.json",
                    json.dumps(data, ensure_ascii=False, default=str, indent=2),
                )

        return export_path

    def list_pending_requests(self, user_id: str) -> List[Dict[str, Any]]:
        """列出用户的待处理删除请求"""
        return [
            r for r in self._requests.values()
            if r["user_id"] == user_id and r["status"] == "requested"
        ]

    def _delete_user_queries(self, db, user_id: str) -> int:
        """删除用户查询记录"""
        try:
            from app.models.query_log import QueryLog
            deleted = db.session.query(QueryLog).filter_by(user_id=user_id).delete(synchronize_session=False)
            return deleted
        except Exception as e:
            logger.warning("Failed to delete user queries: %s", str(e))
            return 0

    def _delete_user_conversations(self, db, user_id: str) -> int:
        """删除用户对话记录"""
        try:
            from app.models.conversation import Conversation
            deleted = db.session.query(Conversation).filter_by(user_id=user_id).delete(synchronize_session=False)
            return deleted
        except Exception as e:
            logger.warning("Failed to delete user conversations: %s", str(e))
            return 0

    def _delete_user_feedback(self, db, user_id: str) -> int:
        """删除用户反馈记录"""
        try:
            from app.models.feedback import Feedback
            deleted = db.session.query(Feedback).filter_by(user_id=user_id).delete(synchronize_session=False)
            return deleted
        except Exception as e:
            logger.warning("Failed to delete user feedback: %s", str(e))
            return 0

    def _delete_user_sessions(self, db, user_id: str) -> int:
        """删除用户会话记录"""
        try:
            from app.models.session import Session
            deleted = db.session.query(Session).filter_by(user_id=user_id).delete(synchronize_session=False)
            return deleted
        except Exception as e:
            logger.warning("Failed to delete user sessions: %s", str(e))
            return 0

    def _delete_user_audit_logs(self, db, user_id: str) -> int:
        """删除用户审计日志"""
        try:
            from app.models.llm_audit import LLMAuditLog
            deleted = db.session.query(LLMAuditLog).filter_by(user_id=user_id).delete(synchronize_session=False)
            return deleted
        except Exception as e:
            logger.warning("Failed to delete user audit logs: %s", str(e))
            return 0

    def _export_user_queries(self, db, user_id: str) -> List[Dict[str, Any]]:
        """导出用户查询记录"""
        try:
            from app.models.query_log import QueryLog
            records = db.session.query(QueryLog).filter_by(user_id=user_id).all()
            return [
                {"query": r.query, "created_at": str(r.created_at)}
                for r in records
            ]
        except Exception:
            return []

    def _export_user_conversations(self, db, user_id: str) -> List[Dict[str, Any]]:
        """导出用户对话记录"""
        try:
            from app.models.conversation import Conversation
            records = db.session.query(Conversation).filter_by(user_id=user_id).all()
            return [
                {"id": r.id, "created_at": str(r.created_at)}
                for r in records
            ]
        except Exception:
            return []

    def _export_user_feedback(self, db, user_id: str) -> List[Dict[str, Any]]:
        """导出用户反馈记录"""
        try:
            from app.models.feedback import Feedback
            records = db.session.query(Feedback).filter_by(user_id=user_id).all()
            return [
                {"id": r.id, "created_at": str(r.created_at)}
                for r in records
            ]
        except Exception:
            return []
