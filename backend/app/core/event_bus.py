"""
事件总线 - 基于Redis Streams的事件驱动架构核心实现

设计思路：
1. 使用Redis Streams作为事件存储，支持消费者组，确保事件不丢失
2. 事件类型枚举定义完整的文档处理生命周期
3. 发布/订阅模式解耦各处理模块
4. 新增处理环节只需订阅已有事件并发布新事件，零侵入

事件流转链路：
DocumentUploaded -> DocumentParsed -> DocumentChunked ->
ChunkEmbedded -> IndexBuilt -> GraphExtracted -> GraphBuilt

使用示例：
    # 发布事件
    bus = EventBus.get_instance()
    bus.publish(EventType.DOCUMENT_UPLOADED, {"document_id": "xxx", "kb_id": "yyy"})

    # 订阅事件
    bus.subscribe(EventType.DOCUMENT_UPLOADED, "doc_parser_group", on_document_uploaded)

    # 消费事件（在Celery worker或独立消费者中）
    bus.consume(EventType.DOCUMENT_UPLOADED, "doc_parser_group", on_document_uploaded)
"""

import json
import time
import uuid
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger


class EventType(str, Enum):
    """事件类型枚举 - 定义文档处理全生命周期事件"""
    DOCUMENT_UPLOADED = "document.uploaded"
    DOCUMENT_PARSED = "document.parsed"
    DOCUMENT_CHUNKED = "document.chunked"
    CHUNK_EMBEDDED = "chunk.embedded"
    INDEX_BUILT = "index.built"
    GRAPH_EXTRACTED = "graph.extracted"
    GRAPH_BUILT = "graph.built"
    DOCUMENT_FAILED = "document.failed"
    INDEX_INVALIDATED = "index.invalidated"
    KNOWLEDGE_BASE_UPDATED = "knowledge_base.updated"


class Event:
    """事件对象 - 封装事件数据和元信息"""

    def __init__(
        self,
        event_type: EventType,
        payload: Dict[str, Any],
        event_id: Optional[str] = None,
        timestamp: Optional[float] = None,
        source: Optional[str] = None,
    ):
        self.event_id = event_id or str(uuid.uuid4())
        self.event_type = event_type if isinstance(event_type, str) else event_type.value
        self.payload = payload
        self.timestamp = timestamp or time.time()
        self.source = source

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "payload": self.payload,
            "timestamp": self.timestamp,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Event":
        return cls(
            event_type=data.get("event_type", ""),
            payload=data.get("payload", {}),
            event_id=data.get("event_id"),
            timestamp=data.get("timestamp"),
            source=data.get("source"),
        )

    def to_stream_entry(self) -> Dict[str, str]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "payload": json.dumps(self.payload, ensure_ascii=False),
            "timestamp": str(self.timestamp),
            "source": self.source or "",
        }

    @classmethod
    def from_stream_entry(cls, entry: Dict[str, str]) -> "Event":
        payload = entry.get("payload", "{}")
        if isinstance(payload, str):
            payload = json.loads(payload)
        return cls(
            event_type=entry.get("event_type", ""),
            payload=payload,
            event_id=entry.get("event_id"),
            timestamp=float(entry.get("timestamp", 0)),
            source=entry.get("source") or None,
        )


class EventBus(SingletonService):
    """
    事件总线 - 基于Redis Streams的发布/订阅实现

    核心能力：
    1. publish: 发布事件到指定事件类型的Stream
    2. subscribe: 注册事件处理器（内存注册表）
    3. consume: 从Stream消费事件并调用处理器
    4. 消费者组: 确保事件只被组内一个消费者处理
    5. 降级: Redis不可用时回退到同步调用

    Stream命名规则: ida:events:{event_type}
    消费者组命名规则: ida:group:{event_type}:{group_name}
    """

    STREAM_PREFIX = "ida:events"
    GROUP_PREFIX = "ida:group"

    def initialize(self):
        self._redis_client = None
        self._handlers: Dict[str, List[Callable]] = {}
        self._available = False
        self._consumer_id = str(uuid.uuid4())[:8]
        self._init_redis()

    def _init_redis(self) -> None:
        """初始化Redis连接"""
        try:
            import redis as redis_lib

            redis_url = self._get_redis_url()
            if redis_url:
                self._redis_client = redis_lib.from_url(
                    redis_url, decode_responses=True,
                )
                self._redis_client.ping()
                self._available = True
                logger.info("EventBus Redis connected: %s", redis_url.split("@")[-1])
            else:
                redis_host = self._get_redis_host()
                redis_port = self._get_redis_port()
                redis_db = self._get_redis_db()
                redis_password = self._get_redis_password()

                kwargs = {
                    "host": redis_host,
                    "port": redis_port,
                    "db": redis_db,
                    "decode_responses": True,
                }
                if redis_password:
                    kwargs["password"] = redis_password

                self._redis_client = redis_lib.Redis(**kwargs)
                self._redis_client.ping()
                self._available = True
                logger.info("EventBus Redis connected: %s:%s/%s", redis_host, redis_port, redis_db)
        except ImportError:
            logger.warning("redis-py not installed, EventBus running in fallback mode")
            self._available = False
        except Exception as e:
            logger.warning("EventBus Redis connection failed: %s, running in fallback mode", str(e))
            self._available = False

    def _check_redis_health(self) -> bool:
        """检查Redis连接健康状态，不可用时尝试重连"""
        if not self._redis_client:
            return False
        try:
            self._redis_client.ping()
            return True
        except Exception:
            self._available = False
            logger.warning("EventBus Redis connection lost, attempting reconnect...")
            try:
                self._init_redis()
                return self._available
            except Exception as e:
                logger.error("EventBus Redis reconnect failed: %s", str(e))
                return False

    @staticmethod
    def _get_redis_url() -> Optional[str]:
        try:
            from flask import current_app
            return current_app.config.get("REDIS_URL")
        except RuntimeError:
            pass
        import os
        return os.environ.get("REDIS_URL")

    @staticmethod
    def _get_redis_host() -> str:
        try:
            from flask import current_app
            url = current_app.config.get("REDIS_URL", "")
            if url:
                return url.split("//")[1].split(":")[0] if "//" in url else "localhost"
        except RuntimeError:
            pass
        import os
        return os.environ.get("REDIS_HOST", "localhost")

    @staticmethod
    def _get_redis_port() -> int:
        import os
        return int(os.environ.get("REDIS_PORT", "6379"))

    @staticmethod
    def _get_redis_db() -> int:
        import os
        return int(os.environ.get("REDIS_DB", "0"))

    @staticmethod
    def _get_redis_password() -> str:
        import os
        return os.environ.get("REDIS_PASSWORD", "")

    def _stream_key(self, event_type: str) -> str:
        return f"{self.STREAM_PREFIX}:{event_type}"

    def _group_name(self, event_type: str, group: str) -> str:
        return f"{self.GROUP_PREFIX}:{event_type}:{group}"

    def publish(
        self,
        event_type: EventType,
        payload: Dict[str, Any],
        source: Optional[str] = None,
    ) -> Optional[str]:
        """
        发布事件

        将事件写入Redis Stream，同时触发内存中注册的同步处理器。

        Args:
            event_type: 事件类型
            payload: 事件数据
            source: 事件来源标识

        Returns:
            Redis Stream entry ID，Redis不可用时返回None
        """
        event = Event(
            event_type=event_type,
            payload=payload,
            source=source,
        )

        stream_id = None
        if self._available and self._redis_client:
            if self._check_redis_health():
                try:
                    stream_key = self._stream_key(event.event_type)
                    stream_id = self._redis_client.xadd(
                        stream_key, event.to_stream_entry(),
                    )
                    logger.debug(
                        "Event published: %s -> %s (stream_id=%s)",
                        event.event_type, event.event_id, stream_id,
                    )
                except Exception as e:
                    logger.error("Event publish failed: %s - %s", event.event_type, str(e))

        self._invoke_handlers(event)

        return stream_id

    def subscribe(
        self,
        event_type: EventType,
        handler: Callable[[Event], None],
    ) -> None:
        """
        注册同步事件处理器

        处理器在publish时同步调用，适用于同一进程内的即时响应。
        对于跨进程的异步处理，请使用consume方法。

        Args:
            event_type: 事件类型
            handler: 事件处理函数，接收Event对象
        """
        key = event_type.value if isinstance(event_type, EventType) else event_type
        if key not in self._handlers:
            self._handlers[key] = []
        self._handlers[key].append(handler)
        logger.info("Event handler registered: %s -> %s", key, handler.__name__)

    def unsubscribe(
        self,
        event_type: EventType,
        handler: Callable[[Event], None],
    ) -> None:
        """取消注册事件处理器"""
        key = event_type.value if isinstance(event_type, EventType) else event_type
        if key in self._handlers:
            self._handlers[key] = [
                h for h in self._handlers[key] if h != handler
            ]

    def consume(
        self,
        event_type: EventType,
        group_name: str,
        handler: Callable[[Event], None],
        count: int = 10,
        block_ms: int = 5000,
    ) -> int:
        """
        从Redis Stream消费事件

        使用消费者组确保事件只被组内一个消费者处理。
        适用于Celery worker或独立消费者进程。

        Args:
            event_type: 事件类型
            group_name: 消费者组名称
            handler: 事件处理函数
            count: 一次最多消费的事件数
            block_ms: 阻塞等待时间（毫秒）

        Returns:
            成功处理的事件数量
        """
        if not self._available or not self._redis_client:
            return 0

        event_type_str = event_type.value if isinstance(event_type, EventType) else event_type
        stream_key = self._stream_key(event_type_str)
        group = self._group_name(event_type_str, group_name)

        self._ensure_consumer_group(stream_key, group)

        try:
            messages = self._redis_client.xreadgroup(
                groupname=group,
                consumername=self._consumer_id,
                streams={stream_key: ">"},
                count=count,
                block=block_ms,
            )
        except Exception as e:
            logger.error("Event consume failed: %s - %s", event_type_str, str(e))
            return 0

        processed = 0
        if not messages:
            return 0

        for stream_name, entries in messages:
            for entry_id, fields in entries:
                try:
                    event = Event.from_stream_entry(fields)
                    handler(event)
                    self._redis_client.xack(stream_name, group, entry_id)
                    processed += 1
                except Exception as e:
                    logger.error(
                        "Event handler failed: %s (entry_id=%s) - %s",
                        event_type_str, entry_id, str(e),
                    )

        return processed

    def _ensure_consumer_group(self, stream_key: str, group: str) -> None:
        """确保消费者组存在"""
        try:
            self._redis_client.xgroup_create(
                stream_key, group, id="0", mkstream=True,
            )
        except Exception as e:
            if "BUSYGROUP" not in str(e):
                logger.warning("Consumer group creation issue: %s - %s", group, str(e))

    def _invoke_handlers(self, event: Event) -> None:
        """调用内存中注册的同步处理器"""
        handlers = self._handlers.get(event.event_type, [])
        for handler in handlers:
            try:
                handler(event)
            except Exception as e:
                logger.error(
                    "Sync event handler failed: %s -> %s - %s",
                    event.event_type, handler.__name__, str(e),
                )

    def get_pending_count(self, event_type: EventType, group_name: str) -> int:
        """获取消费者组中待处理的事件数量"""
        if not self._available or not self._redis_client:
            return 0

        event_type_str = event_type.value if isinstance(event_type, EventType) else event_type
        stream_key = self._stream_key(event_type_str)
        group = self._group_name(event_type_str, group_name)

        try:
            info = self._redis_client.xpending(stream_key, group)
            return info.get("pending", 0) if isinstance(info, dict) else 0
        except Exception:
            return 0

    def get_stream_length(self, event_type: EventType) -> int:
        """获取Stream中的事件数量"""
        if not self._available or not self._redis_client:
            return 0

        event_type_str = event_type.value if isinstance(event_type, EventType) else event_type
        stream_key = self._stream_key(event_type_str)

        try:
            return self._redis_client.xlen(stream_key)
        except Exception:
            return 0

    @property
    def is_available(self) -> bool:
        return self._available

    def shutdown(self) -> None:
        """关闭事件总线，释放Redis连接和处理器"""
        handler_count = sum(len(v) for v in self._handlers.values())
        self._handlers.clear()
        if self._redis_client:
            try:
                self._redis_client.close()
            except Exception:
                pass
            self._redis_client = None
        self._available = False
        logger.info("EventBus shutdown, cleared %d handlers", handler_count)
