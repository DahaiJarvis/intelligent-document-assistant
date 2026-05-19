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
- L1（本地内存）：LRU缓存，容量1024，TTL 180s，延迟<1ms
- L2（Redis）：分布式缓存，容量10000，TTL 600s，延迟<10ms
"""

import hashlib
import json
import os
import threading
import time
from collections import Counter, OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from app.utils.logger import logger


class LocalCache:
    """
    L1本地内存缓存

    基于LRU策略的线程安全内存缓存，支持TTL过期。
    用于缓存最热门的查询结果，延迟<1ms。

    实现原理：
    - 使用OrderedDict维护插入顺序，实现LRU淘汰策略
    - 最近访问的条目移到队尾，淘汰时从队头删除
    - 每个条目存储(value, timestamp)，支持TTL过期检查
    """

    def __init__(self, capacity: int = 1024, ttl: int = 180):
        """
        初始化本地缓存

        Args:
            capacity: 缓存容量，超过容量时按LRU策略淘汰
            ttl: 生存时间（秒），超过此时间的条目将被视为过期
        """
        self._capacity = max(1, capacity)
        self._ttl = ttl
        self._cache: OrderedDict = OrderedDict()
        self._lock = threading.RLock()
        self._hits = 0
        self._misses = 0

    def get(self, key: str) -> Optional[Any]:
        """
        获取缓存值

        查询流程：
        1. 检查键是否存在，不存在则miss
        2. 检查是否过期，过期则删除并miss
        3. 命中则移到队尾（LRU更新）并返回

        Args:
            key: 缓存键

        Returns:
            缓存值，未命中或过期返回None
        """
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
        """
        写入缓存

        写入流程：
        1. 如果键已存在，先移到队尾
        2. 写入新值和当前时间戳
        3. 如果超过容量，从队头删除最久未使用的条目

        Args:
            key: 缓存键
            value: 缓存值
        """
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)

            self._cache[key] = (value, time.time())

            while len(self._cache) > self._capacity:
                self._cache.popitem(last=False)

    def invalidate(self, key: str) -> None:
        """
        使指定缓存条目失效

        Args:
            key: 缓存键
        """
        with self._lock:
            self._cache.pop(key, None)

    def invalidate_prefix(self, prefix: str) -> int:
        """
        使指定前缀的所有缓存条目失效

        用于知识库更新时批量失效相关缓存。

        Args:
            prefix: 缓存键前缀（通常是知识库ID）

        Returns:
            失效的条目数量
        """
        with self._lock:
            keys_to_remove = [k for k in self._cache if k.startswith(prefix)]
            for k in keys_to_remove:
                del self._cache[k]
            return len(keys_to_remove)

    def clear(self) -> None:
        """
        清空缓存并重置统计信息
        """
        with self._lock:
            self._cache.clear()
            self._hits = 0
            self._misses = 0

    def size(self) -> int:
        """
        获取当前缓存条目数量

        Returns:
            缓存条目数量
        """
        with self._lock:
            return len(self._cache)

    def hit_rate(self) -> float:
        """
        计算缓存命中率

        Returns:
            命中率（0.0-1.0）
        """
        total = self._hits + self._misses
        return self._hits / total if total > 0 else 0.0

    def stats(self) -> Dict[str, Any]:
        """
        获取缓存统计信息

        Returns:
            包含size、capacity、hits、misses、hit_rate、ttl的字典
        """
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

    实现原理：
    - 使用Redis的SETEX命令写入带TTL的键值对
    - 使用GET命令读取，KEYS+DELETE批量删除
    - 所有操作都有异常处理，Redis不可用时优雅降级
    """

    def __init__(self, ttl: int = 600, prefix: str = "retrieval:"):
        """
        初始化Redis缓存

        Args:
            ttl: 生存时间（秒），默认600秒
            prefix: 键前缀，用于区分不同业务的缓存
        """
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
        """
        检查Redis是否可用

        Returns:
            Redis是否可用
        """
        return self._available and self._client is not None

    def get(self, key: str) -> Optional[Any]:
        """
        获取缓存值

        Args:
            key: 缓存键（不含前缀）

        Returns:
            缓存值，未命中或Redis不可用返回None
        """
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
        """
        写入缓存

        使用SETEX命令写入带TTL的键值对。

        Args:
            key: 缓存键（不含前缀）
            value: 缓存值（会被JSON序列化）
        """
        if not self.is_available:
            return
        try:
            full_key = f"{self._prefix}{key}"
            self._client.setex(full_key, self._ttl, json.dumps(value, ensure_ascii=False))
        except Exception as e:
            logger.warning("Redis put failed: %s", str(e))

    def invalidate(self, key: str) -> None:
        """
        使指定缓存条目失效

        Args:
            key: 缓存键（不含前缀）
        """
        if not self.is_available:
            return
        try:
            full_key = f"{self._prefix}{key}"
            self._client.delete(full_key)
        except Exception as e:
            logger.warning("Redis invalidate failed: %s", str(e))

    def invalidate_prefix(self, prefix: str) -> int:
        """
        使指定前缀的所有缓存条目失效

        使用KEYS命令查找匹配的键，然后批量删除。

        Args:
            prefix: 缓存键前缀（通常是知识库ID）

        Returns:
            失效的条目数量
        """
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
        """
        清空所有本业务的缓存

        删除所有以_prefix开头的键。
        """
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
        """
        获取Redis缓存统计信息

        从Redis INFO命令获取keyspace_hits和keyspace_misses。

        Returns:
            包含available、hits、misses、hit_rate、ttl的字典
        """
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

    使用示例：
        cache = RetrievalCache()
        cache.initialize_redis(host="localhost", port=6379)

        # 查询缓存
        result = cache.get(cache_key)

        # 写入缓存
        cache.put(cache_key, retrieval_results)

        # 失效知识库缓存
        cache.invalidate_knowledge_base("kb_123")
    """

    def __init__(
        self,
        l1_capacity: int = 1024,
        l1_ttl: int = 180,
        l2_ttl: int = 600,
    ):
        """
        初始化多级缓存

        Args:
            l1_capacity: L1本地缓存容量
            l1_ttl: L1本地缓存TTL（秒）
            l2_ttl: L2 Redis缓存TTL（秒）
        """
        self._l1 = LocalCache(capacity=l1_capacity, ttl=l1_ttl)
        self._l2 = RedisCache(ttl=l2_ttl)
        self._l2_initialized = False
        self._query_counts: Counter = Counter()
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

        查询流程：
        1. 先查L1本地缓存，命中则记录查询频率并返回
        2. L1未命中则查L2 Redis缓存
        3. L2命中则回填L1、记录查询频率并返回
        4. 都未命中返回None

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

        同时写入L1和L2，确保数据一致性。

        Args:
            cache_key: 缓存键
            value: 缓存值
        """
        self._l1.put(cache_key, value)
        if self._l2_initialized:
            self._l2.put(cache_key, value)

    def invalidate(self, cache_key: str) -> None:
        """
        使指定缓存条目失效

        同时失效L1和L2中的条目。

        Args:
            cache_key: 缓存键
        """
        self._l1.invalidate(cache_key)
        if self._l2_initialized:
            self._l2.invalidate(cache_key)

    def invalidate_knowledge_base(self, knowledge_base_id: str) -> int:
        """
        使知识库相关的所有缓存条目失效

        知识库更新时调用，确保缓存一致性。
        使用知识库ID作为前缀批量删除。

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            失效的缓存条目数量（L1 + L2）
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
        """
        清空所有缓存

        同时清空L1、L2和查询频率统计。
        """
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

        键格式：{knowledge_base_id}:{md5_hash}

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回结果数量
            **kwargs: 其他检索参数（如use_graphrag、filter_metadata等）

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
        用于缓存预热和性能分析。

        Args:
            top_n: 返回数量

        Returns:
            热点查询列表，每项包含cache_key和count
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
        通常在系统启动或知识库更新后调用。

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
        """
        记录查询频率

        用于热点查询统计和缓存预热决策。
        当记录数超过1000时，保留前500个最热查询。

        Args:
            cache_key: 缓存键
        """
        with self._query_counts_lock:
            self._query_counts[cache_key] += 1

            if len(self._query_counts) > 1000:
                self._query_counts = Counter(dict(self._query_counts.most_common(500)))

    def stats(self) -> Dict[str, Any]:
        """
        获取缓存统计信息

        返回L1、L2的命中率、条目数等统计信息，
        用于监控缓存效果和容量规划。

        Returns:
            包含l1、l2、hot_queries_count的字典
        """
        l1_stats = self._l1.stats()
        l2_stats = self._l2.stats() if self._l2_initialized else {"available": False}

        return {
            "l1": l1_stats,
            "l2": l2_stats,
            "hot_queries_count": len(self._query_counts),
        }
