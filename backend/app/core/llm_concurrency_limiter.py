"""
LLM并发控制器 - 限制LLM同时调用的数量

功能：
1. 信号量控制并发数
2. 排队等待机制
3. 并发统计
4. 线程安全
"""

import threading
import time
from typing import Any, Dict


class LLMConcurrencyLimiter:
    """LLM并发控制器"""

    def __init__(self, max_concurrent: int = 10, max_queue: int = 50):
        self._max_concurrent = max_concurrent
        self._max_queue = max_queue
        self._semaphore = threading.Semaphore(max_concurrent)
        self._active_count = 0
        self._lock = threading.Lock()
        self._total_acquired = 0
        self._total_rejected = 0

    def acquire(self, timeout: float = 5.0) -> bool:
        """获取并发许可"""
        acquired = self._semaphore.acquire(timeout=timeout)
        if acquired:
            with self._lock:
                self._active_count += 1
                self._total_acquired += 1
            return True
        else:
            with self._lock:
                self._total_rejected += 1
            return False

    def release(self) -> None:
        """释放并发许可"""
        with self._lock:
            self._active_count -= 1
        self._semaphore.release()

    @property
    def stats(self) -> Dict[str, Any]:
        """并发统计"""
        with self._lock:
            return {
                "active": self._active_count,
                "max_concurrent": self._max_concurrent,
                "total_acquired": self._total_acquired,
                "total_rejected": self._total_rejected,
            }
