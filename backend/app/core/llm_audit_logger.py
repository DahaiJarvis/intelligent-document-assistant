"""
LLM调用审计日志 - 记录LLM调用的审计信息

功能：
1. 记录每次LLM调用的元数据
2. 存储prompt哈希而非原文（隐私保护）
3. 支持错误状态记录
"""

import hashlib
import time
import uuid
from typing import Any, Dict, List, Optional

from app.utils.logger import logger


class LLMAuditLogger:
    """LLM调用审计日志"""

    def __init__(self):
        self._logs: List[Dict[str, Any]] = []

    def log_call(
        self,
        request_id: str,
        user_id: str,
        provider: str,
        model: str,
        prompt: str,
        completion: str,
        token_usage: Dict[str, int],
        duration_ms: int,
        status: str = "success",
        error_message: Optional[str] = None,
    ) -> Dict[str, Any]:
        """记录LLM调用"""
        prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()

        log_entry = {
            "id": str(uuid.uuid4()),
            "request_id": request_id,
            "user_id": user_id,
            "provider": provider,
            "model": model,
            "prompt_hash": prompt_hash,
            "completion_length": len(completion) if completion else 0,
            "token_usage": token_usage,
            "duration_ms": duration_ms,
            "status": status,
            "error_message": error_message,
            "timestamp": time.time(),
        }

        self._logs.append(log_entry)
        logger.info("LLM audit log: request_id=%s, provider=%s, status=%s", request_id, provider, status)

        return log_entry
