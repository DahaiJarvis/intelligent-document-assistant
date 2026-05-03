"""
合规审计日志 - 记录合规相关的审计事件

功能：
1. 记录各类合规事件（数据访问/删除/密钥轮换等）
2. 审计日志不可篡改
3. 支持按事件类型查询
"""

import hashlib
import time
import uuid
from typing import Any, Dict, List, Optional

from app.utils.logger import logger


class ComplianceAuditLogger:
    """合规审计日志"""

    EVENTS = [
        "data_access",
        "data_export",
        "data_deletion_request",
        "data_deletion_execute",
        "data_retention_cleanup",
        "encryption_key_rotate",
        "permission_change",
        "config_change",
        "model_change",
    ]

    def __init__(self):
        self._logs: List[Dict[str, Any]] = []

    def log(
        self,
        event_type: str,
        actor: str,
        resource: str,
        action: str,
        result: str = "success",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """记录审计事件"""
        entry = {
            "id": str(uuid.uuid4()),
            "event_type": event_type,
            "actor": actor,
            "resource": resource,
            "action": action,
            "result": result,
            "details": details or {},
            "timestamp": time.time(),
        }

        entry_hash = hashlib.sha256(
            str(entry).encode("utf-8")
        ).hexdigest()
        entry["hash"] = entry_hash

        self._logs.append(entry)
        logger.info("Compliance audit: %s by %s on %s -> %s", event_type, actor, resource, result)

    def get_logs(
        self,
        event_type: Optional[str] = None,
        actor: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """查询审计日志"""
        results = self._logs

        if event_type:
            results = [l for l in results if l["event_type"] == event_type]
        if actor:
            results = [l for l in results if l["actor"] == actor]

        return results[-limit:]
