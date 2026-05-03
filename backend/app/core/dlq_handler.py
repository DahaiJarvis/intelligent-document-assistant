"""
死信队列处理器 - 处理Celery失败任务

功能：
1. 记录失败任务到DLQ
2. 支持重试DLQ任务
3. 清理过期DLQ任务
4. 超过最大重试次数标记为abandoned
"""

import time
import uuid
from typing import Any, Dict, List, Optional

from app.utils.logger import logger


class DeadLetterQueueHandler:
    """死信队列处理器"""

    MAX_RETRIES = 3

    def __init__(self):
        self._tasks: Dict[str, Dict[str, Any]] = {}

    def handle_failed_task(
        self,
        task_name: str,
        task_id: str,
        args: tuple = (),
        kwargs: Optional[Dict] = None,
        error: str = "",
    ) -> str:
        """记录失败任务到DLQ"""
        dlq_id = f"dlq_{uuid.uuid4().hex[:12]}"
        self._tasks[dlq_id] = {
            "id": dlq_id,
            "task_name": task_name,
            "task_id": task_id,
            "args": args,
            "kwargs": kwargs or {},
            "error": error,
            "status": "pending",
            "retry_count": 0,
            "created_at": time.time(),
        }
        logger.info("Task added to DLQ: %s (dlq_id=%s)", task_name, dlq_id)
        return dlq_id

    def get_dlq_tasks(self, status: str = "pending") -> List[Dict[str, Any]]:
        """获取DLQ任务列表"""
        return [
            task for task in self._tasks.values()
            if task["status"] == status
        ]

    def retry_task(self, dlq_id: str) -> bool:
        """重试DLQ任务"""
        task = self._tasks.get(dlq_id)
        if task is None:
            return False

        task["retry_count"] += 1

        if task["retry_count"] >= self.MAX_RETRIES:
            task["status"] = "abandoned"
            logger.warning("Task abandoned after %d retries: %s", task["retry_count"], task["task_name"])
            return True

        task["status"] = "pending"
        return True

    def purge_dlq(self, before_days: int = 30) -> int:
        """清理过期DLQ任务"""
        cutoff = time.time() - (before_days * 86400)
        to_remove = [
            dlq_id for dlq_id, task in self._tasks.items()
            if task["created_at"] < cutoff
        ]
        for dlq_id in to_remove:
            del self._tasks[dlq_id]
        return len(to_remove)
