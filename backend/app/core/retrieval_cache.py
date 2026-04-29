"""
检索缓存优化模块

提供多级缓存策略，优化检索响应速度，实现热点查询<200ms的目标。

核心特性：
1. 两级缓存架构：L1本地内存缓存 + L2 Redis缓存
2. 智能缓存策略：基于查询频率和结果稳定性的自适应缓存
3. 缓存预热：对高频查询自动预热缓存
4. 缓存失效：知识库更新时自动失效相关缓存
5. 缓存统计：命中率、延迟等指标监控

技术指标：
- 热点查询响应：<200ms
- 缓存命中率：>60%（稳态）
- QPS：>1000
- 缓存一致性：知识库更新后<5s失效

缓存层级：
- L1（本地内存）：LRU缓存，容量256，TTL 300s，延迟<1ms
- L2（Redis）：分布式缓存，容量10000，TTL 600s，延迟<10ms
"""

import hashlib
import json
import os
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from app.utils.logger import logger


class LocalCache:
    """
    L1本地内存缓存

    基于LRU策略的线程安全内存缓存，支持TTL过期。
    用于缓存最热门的查询结果，延迟<1ms。
    """

    def __init__(self, capacity: int = 256, ttl: int = 300):
        self._capacity = max(1, capacity)
        self._ttl = ttl
        self._cache: OrderedDict = OrderedDict()
        self._lock = threading.RLock()
        self._hits = 0
        self._misses = 0

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            if key not in self._cache:
                self._misses += 1
                return None
            value, timestamp = self._cache[key]
            if self._ttl and (time.time() - timestamp) > self._ttl:
                del self._cache[key]
                self._misses += 1
                return None
            self._cache.move_to_end(key)
            self._hits += 1
            return value

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
            self._cache[key] = (value, time.time())
            while len(self._cache) > self._capacity:
                self._cache.popitem(last=False)

    def invalidate(self, key: str) -> None:
        with self._lock:
            self._cache.pop(key, None)

    def invalidate_prefix(self, prefix: str) -> int:
        """使指定前缀的所有缓存条目失效"""
        with self._lock:
            keys_to_remove = [k for k in self._cache if k.startswith(prefix)]
            for k in keys_to_remove:
                del self._cache[k]
            return len(keys_to_remove)

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
            self._hits = 0
            self._misses = 0

    def size(self) -> int:
        with self._lock:
            return len(self._cache)

    def hit_rate(self) -> float:
        total = self._hits + self._misses
        return self._hits / total if total > 0 else 0.0

    def stats(self) -> Dict[str, Any]:
        return {
            "size": self.size(),
            "capacity": self._capacity,
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": self.hit_rate(),
            "ttl": self._ttl,
        }


class RedisCache:
    """
    L2 Redis分布式缓存

    支持跨进程共享的分布式缓存，延迟<10ms。
    当Redis不可用时自动降级为空操作（不影响业务）。
    """

    def __init__(self, ttl: int = 600, prefix: str = "retrieval:"):
        self._ttl = ttl
        self._prefix = prefix
        self._client = None
        self._available = False

    def initialize(
        self,
        host: str = "localhost",
        port: int = 6379,
        db: int = 0,
        password: str = "",
    ) -> bool:
        """
        初始化Redis连接

        Args:
            host: Redis服务地址
            port: Redis服务端口
            db: 数据库编号
            password: 密码

        Returns:
            连接是否成功
        """
        try:
            import redis

            kwargs = {"host": host, "port": port, "db": db, "decode_responses": True}
            if password:
                kwargs["password"] = password

            self._client = redis.Redis(**kwargs)
            self._client.ping()
            self._available = True
            logger.info("Redis cache connected: %s:%s/%s", host, port, db)
            return True
        except ImportError:
            logger.warning("redis-py not installed, L2 cache disabled")
            self._available = False
            return False
        except Exception as e:
            logger.warning("Redis connection failed: %s, L2 cache disabled", str(e))
            self._available = False
            return False

    @property
    def is_available(self) -> bool:
        return self._available and self._client is not None

    def get(self, key: str) -> Optional[Any]:
        if not self.is_available:
            return None
        try:
            full_key = f"{self._prefix}{key}"
            data = self._client.get(full_key)
            if data is None:
                return None
            return json.loads(data)
        except Exception as e:
            logger.warning("Redis get failed: %s", str(e))
            return None

    def put(self, key: str, value: Any) -> None:
        if not self.is_available:
            return
        try:
            full_key = f"{self._prefix}{key}"
            self._client.setex(full_key, self._ttl, json.dumps(value, ensure_ascii=False))
        except Exception as e:
            logger.warning("Redis put failed: %s", str(e))

    def invalidate(self, key: str) -> None:
        if not self.is_available:
            return
        try:
            full_key = f"{self._prefix}{key}"
            self._client.delete(full_key)
        except Exception as e:
            logger.warning("Redis invalidate failed: %s", str(e))

    def invalidate_prefix(self, prefix: str) -> int:
        """使指定前缀的所有缓存条目失效"""
        if not self.is_available:
            return 0
        try:
            pattern = f"{self._prefix}{prefix}*"
            keys = self._client.keys(pattern)
            if keys:
                return self._client.delete(*keys)
            return 0
        except Exception as e:
            logger.warning("Redis invalidate_prefix failed: %s", str(e))
            return 0

    def clear(self) -> None:
        if not self.is_available:
            return
        try:
            pattern = f"{self._prefix}*"
            keys = self._client.keys(pattern)
            if keys:
                self._client.delete(*keys)
        except Exception as e:
            logger.warning("Redis clear failed: %s", str(e))

    def stats(self) -> Dict[str, Any]:
        if not self.is_available:
            return {"available": False}
        try:
            info = self._client.info("stats")
            return {
                "available": True,
                "hits": info.get("keyspace_hits", 0),
                "misses": info.get("keyspace_misses", 0),
                "hit_rate": (
                    info.get("keyspace_hits", 0)
                    / max(1, info.get("keyspace_hits", 0) + info.get("keyspace_misses", 0))
                ),
                "ttl": self._ttl,
            }
        except Exception:
            return {"available": False}


class RetrievalCache:
    """
    检索缓存 - 多级缓存管理器

    实现L1本地内存 + L2 Redis的两级缓存架构，
    提供统一的缓存接口和自动失效机制。

    缓存策略：
    1. 查询时先查L1，命中直接返回（延迟<1ms）
    2. L1未命中查L2，命中则回填L1并返回（延迟<10ms）
    3. L2未命中则执行实际检索，结果写入L1和L2
    4. 知识库更新时，自动失效该知识库的所有缓存条目

    技术指标：
    - 热点查询响应：<200ms
    - 缓存命中率：>60%（稳态）
    - QPS：>1000
    """

    def __init__(
        self,
        l1_capacity: int = 256,
        l1_ttl: int = 300,
        l2_ttl: int = 600,
    ):
        self._l1 = LocalCache(capacity=l1_capacity, ttl=l1_ttl)
        self._l2 = RedisCache(ttl=l2_ttl)
        self._l2_initialized = False
        self._query_counts: Dict[str, int] = {}
        self._query_counts_lock = threading.RLock()

    def initialize_redis(
        self,
        host: str = "localhost",
        port: int = 6379,
        db: int = 0,
        password: str = "",
    ) -> bool:
        """
        初始化Redis L2缓存

        Args:
            host: Redis服务地址
            port: Redis服务端口
            db: 数据库编号
            password: 密码

        Returns:
            连接是否成功
        """
        self._l2_initialized = self._l2.initialize(host, port, db, password)
        return self._l2_initialized

    def get(self, cache_key: str) -> Optional[Any]:
        """
        多级缓存查询

        查询顺序：L1 -> L2 -> None

        Args:
            cache_key: 缓存键

        Returns:
            缓存值，未命中返回None
        """
        result = self._l1.get(cache_key)
        if result is not None:
            self._record_query(cache_key)
            return result

        if self._l2_initialized:
            result = self._l2.get(cache_key)
            if result is not None:
                self._l1.put(cache_key, result)
                self._record_query(cache_key)
                return result

        return None

    def put(self, cache_key: str, value: Any) -> None:
        """
        写入多级缓存

        同时写入L1和L2。

        Args:
            cache_key: 缓存键
            value: 缓存值
        """
        self._l1.put(cache_key, value)
        if self._l2_initialized:
            self._l2.put(cache_key, value)

    def invalidate(self, cache_key: str) -> None:
        """使指定缓存条目失效"""
        self._l1.invalidate(cache_key)
        if self._l2_initialized:
            self._l2.invalidate(cache_key)

    def invalidate_knowledge_base(self, knowledge_base_id: str) -> int:
        """
        使知识库相关的所有缓存条目失效

        知识库更新时调用，确保缓存一致性。

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            失效的缓存条目数量
        """
        prefix = f"{knowledge_base_id}:"
        l1_count = self._l1.invalidate_prefix(prefix)
        l2_count = 0
        if self._l2_initialized:
            l2_count = self._l2.invalidate_prefix(prefix)

        logger.info(
            "Invalidated cache for kb_%s: L1=%d, L2=%d",
            knowledge_base_id, l1_count, l2_count,
        )
        return l1_count + l2_count

    def clear(self) -> None:
        """清空所有缓存"""
        self._l1.clear()
        if self._l2_initialized:
            self._l2.clear()
        with self._query_counts_lock:
            self._query_counts.clear()

    def generate_key(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        **kwargs,
    ) -> str:
        """
        生成缓存键

        基于知识库ID、查询文本和检索参数生成唯一缓存键。
        使用MD5哈希避免键过长和特殊字符问题。

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回结果数量
            **kwargs: 其他检索参数

        Returns:
            缓存键字符串
        """
        key_parts = [knowledge_base_id, query, str(top_k)]
        for k, v in sorted(kwargs.items()):
            key_parts.append(f"{k}={v}")
        key_str = ":".join(key_parts)
        key_hash = hashlib.md5(key_str.encode()).hexdigest()
        return f"{knowledge_base_id}:{key_hash}"

    def get_hot_queries(self, top_n: int = 10) -> List[Dict[str, Any]]:
        """
        获取热点查询列表

        按查询频率排序，返回Top-N热点查询。

        Args:
            top_n: 返回数量

        Returns:
            热点查询列表
        """
        with self._query_counts_lock:
            sorted_queries = sorted(
                self._query_counts.items(),
                key=lambda x: x[1],
                reverse=True,
            )
            return [
                {"cache_key": k, "count": v}
                for k, v in sorted_queries[:top_n]
            ]

    def warmup(
        self,
        knowledge_base_id: str,
        queries: List[str],
        retriever_fn,
        top_k: int = 5,
    ) -> int:
        """
        缓存预热

        对指定查询列表执行检索并缓存结果，用于提升首次查询的响应速度。

        Args:
            knowledge_base_id: 知识库ID
            queries: 需要预热的查询列表
            retriever_fn: 检索函数，接受(query, top_k)参数
            top_k: 返回结果数量

        Returns:
            成功预热的查询数量
        """
        warmed = 0
        for query in queries:
            cache_key = self.generate_key(knowledge_base_id, query, top_k)
            if self.get(cache_key) is not None:
                continue

            try:
                results = retriever_fn(query, top_k)
                self.put(cache_key, results)
                warmed += 1
            except Exception as e:
                logger.warning("Cache warmup failed for query '%s': %s", query, str(e))

        logger.info("Cache warmup: %d/%d queries warmed for kb_%s", warmed, len(queries), knowledge_base_id)
        return warmed

    def _record_query(self, cache_key: str) -> None:
        """记录查询频率（用于热点查询统计）"""
        with self._query_counts_lock:
            self._query_counts[cache_key] = self._query_counts.get(cache_key, 0) + 1
            if len(self._query_counts) > 1000:
                sorted_keys = sorted(
                    self._query_counts,
                    key=self._query_counts.get,
                    reverse=True,
                )
                self._query_counts = {k: self._query_counts[k] for k in sorted_keys[:500]}

    def stats(self) -> Dict[str, Any]:
        """获取缓存统计信息"""
        l1_stats = self._l1.stats()
        l2_stats = self._l2.stats() if self._l2_initialized else {"available": False}

        return {
            "l1": l1_stats,
            "l2": l2_stats,
            "hot_queries_count": len(self._query_counts),
        }
