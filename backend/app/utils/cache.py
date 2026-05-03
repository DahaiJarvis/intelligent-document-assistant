import threading
import time
from collections import OrderedDict
from typing import Any, Optional


class LRUCache:
    """
    基于有序字典的LRU缓存实现

    线程安全的最近最少使用缓存，支持TTL过期策略。
    当缓存容量达到上限时，自动淘汰最久未访问的条目。

    Args:
        capacity: 缓存最大容量
        ttl: 缓存条目生存时间（秒），None表示永不过期
    """

    def __init__(self, capacity: int = 256, ttl: Optional[int] = 300):
        self._capacity = max(1, capacity)
        self._ttl = ttl
        self._cache: OrderedDict = OrderedDict()
        self._lock = threading.RLock()

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            if key not in self._cache:
                return None
            value, timestamp = self._cache[key]
            if self._ttl and (time.time() - timestamp) > self._ttl:
                del self._cache[key]
                return None
            self._cache.move_to_end(key)
            return value

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
            self._cache[key] = (value, time.time())
            while len(self._cache) > self._capacity:
                self._cache.popitem(last=False)

    def invalidate(self, key: str) -> None:
        """使指定缓存条目失效（删除）"""
        with self._lock:
            self._cache.pop(key, None)

    def invalidate_prefix(self, prefix: str) -> int:
        """使指定前缀的所有缓存条目失效，返回失效数量"""
        with self._lock:
            keys_to_remove = [k for k in self._cache if k.startswith(prefix)]
            for k in keys_to_remove:
                del self._cache[k]
            return len(keys_to_remove)

    def clear(self) -> None:
        """清空所有缓存条目"""
        with self._lock:
            self._cache.clear()

    def size(self) -> int:
        """返回当前缓存条目数量"""
        with self._lock:
            return len(self._cache)
