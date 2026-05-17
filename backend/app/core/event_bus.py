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
    """
    事件类型枚举 - 定义文档处理全生命周期事件

    事件流转链路（正常流程）：
    DOCUMENT_UPLOADED -> DOCUMENT_PARSED -> DOCUMENT_CHUNKED ->
    CHUNK_EMBEDDED -> INDEX_BUILT -> GRAPH_EXTRACTED -> GRAPH_BUILT

    异常流程：
    任意阶段失败 -> DOCUMENT_FAILED

    缓存失效：
    INDEX_INVALIDATED: 索引被删除或更新时触发
    KNOWLEDGE_BASE_UPDATED: 知识库配置变更时触发
    """

    # 文档上传完成，等待解析
    DOCUMENT_UPLOADED = "document.uploaded"
    # 文档解析完成，等待分块
    DOCUMENT_PARSED = "document.parsed"
    # 文档分块完成，等待向量化
    DOCUMENT_CHUNKED = "document.chunked"
    # 分块向量化完成，等待索引构建
    CHUNK_EMBEDDED = "chunk.embedded"
    # 向量索引构建完成
    INDEX_BUILT = "index.built"
    # 知识图谱实体抽取完成
    GRAPH_EXTRACTED = "graph.extracted"
    # 知识图谱构建完成
    GRAPH_BUILT = "graph.built"
    # 文档处理失败
    DOCUMENT_FAILED = "document.failed"
    # 索引失效（删除/更新）
    INDEX_INVALIDATED = "index.invalidated"
    # 知识库更新
    KNOWLEDGE_BASE_UPDATED = "knowledge_base.updated"


class Event:
    """
    事件对象 - 封装事件数据和元信息

    事件包含以下核心属性：
    - event_id: 全局唯一事件ID，用于追踪和去重
    - event_type: 事件类型，来自EventType枚举
    - payload: 事件负载数据，包含业务相关信息
    - timestamp: 事件发生时间戳
    - source: 事件来源标识（可选）

    序列化支持：
    - to_dict/from_dict: 字典格式，用于JSON序列化
    - to_stream_entry/from_stream_entry: Redis Stream格式，用于持久化存储
    """

    def __init__(
        self,
        event_type: EventType,
        payload: Dict[str, Any],
        event_id: Optional[str] = None,
        timestamp: Optional[float] = None,
        source: Optional[str] = None,
    ):
        """
        初始化事件对象

        Args:
            event_type: 事件类型（EventType枚举或字符串）
            payload: 事件负载数据
            event_id: 事件ID，不传则自动生成UUID
            timestamp: 时间戳，不传则使用当前时间
            source: 事件来源标识
        """
        self.event_id = event_id or str(uuid.uuid4())
        self.event_type = event_type if isinstance(event_type, str) else event_type.value
        self.payload = payload
        self.timestamp = timestamp or time.time()
        self.source = source

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典格式，用于JSON序列化"""
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "payload": self.payload,
            "timestamp": self.timestamp,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Event":
        """从字典创建事件对象"""
        return cls(
            event_type=data.get("event_type", ""),
            payload=data.get("payload", {}),
            event_id=data.get("event_id"),
            timestamp=data.get("timestamp"),
            source=data.get("source"),
        )

    def to_stream_entry(self) -> Dict[str, str]:
        """
        转换为Redis Stream条目格式

        Redis Stream要求所有字段值都是字符串类型。
        payload会被JSON序列化为字符串。
        """
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "payload": json.dumps(self.payload, ensure_ascii=False),
            "timestamp": str(self.timestamp),
            "source": self.source or "",
        }

    @classmethod
    def from_stream_entry(cls, entry: Dict[str, str]) -> "Event":
        """
        从Redis Stream条目创建事件对象

        Args:
            entry: Redis Stream返回的条目数据，所有值都是字符串

        Returns:
            Event对象
        """
        payload = entry.get("payload", "{}")
        # payload是JSON字符串，需要解析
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

    使用模式：
    - 同步模式：publish时直接调用内存中注册的handler
    - 异步模式：通过consume从Redis Stream消费事件，适合Celery worker

    降级策略：
    - Redis不可用时，publish仍可工作（仅触发同步handler）
    - consume在Redis不可用时返回0（无事件可消费）
    """

    # Stream键前缀
    STREAM_PREFIX = "ida:events"
    # 消费者组键前缀
    GROUP_PREFIX = "ida:group"

    def initialize(self):
        """
        初始化事件总线

        初始化内容：
        - _redis_client: Redis客户端实例
        - _handlers: 同步事件处理器注册表 {event_type: [handler1, handler2, ...]}
        - _available: Redis是否可用
        - _consumer_id: 消费者唯一标识（用于消费者组）
        """
        self._redis_client = None
        self._handlers: Dict[str, List[Callable]] = {}
        self._available = False
        self._consumer_id = str(uuid.uuid4())[:8]
        self._init_redis()

    def _init_redis(self) -> None:
        """
        初始化Redis连接

        连接策略：
        1. 优先使用REDIS_URL环境变量（完整连接字符串）
        2. 否则使用REDIS_HOST/REDIS_PORT/REDIS_DB/REDIS_PASSWORD组合

        初始化失败时自动降级为fallback模式，不影响同步事件处理。
        """
        try:
            import redis as redis_lib

            # 优先使用REDIS_URL
            redis_url = self._get_redis_url()
            if redis_url:
                self._redis_client = redis_lib.from_url(
                    redis_url, decode_responses=True,
                )
                self._redis_client.ping()
                self._available = True
                # 隐藏密码，只显示主机信息
                logger.info("EventBus Redis connected: %s", redis_url.split("@")[-1])
            else:
                # 使用分离的配置参数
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
            # redis-py未安装，降级为fallback模式
            logger.warning("redis-py not installed, EventBus running in fallback mode")
            self._available = False
        except Exception as e:
            # Redis连接失败，降级为fallback模式
            logger.warning("EventBus Redis connection failed: %s, running in fallback mode", str(e))
            self._available = False

    def _check_redis_health(self) -> bool:
        """
        检查Redis连接健康状态

        健康检查流程：
        1. 发送PING命令检查连接
        2. 如果失败，标记为不可用并尝试重连
        3. 重连成功后恢复可用状态

        Returns:
            True表示Redis可用，False表示不可用
        """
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
        """
        获取Redis连接URL

        优先从Flask应用配置读取，失败则从环境变量读取。
        URL格式: redis://[:password]@host:port/db
        """
        try:
            from flask import current_app
            return current_app.config.get("REDIS_URL")
        except RuntimeError:
            # 不在Flask应用上下文中，从环境变量读取
            pass
        import os
        return os.environ.get("REDIS_URL")

    @staticmethod
    def _get_redis_host() -> str:
        """
        获取Redis主机地址

        如果配置了REDIS_URL，从中解析主机地址。
        否则从REDIS_HOST环境变量读取，默认localhost。
        """
        try:
            from flask import current_app
            url = current_app.config.get("REDIS_URL", "")
            if url:
                # 从URL解析主机: redis://user:pass@host:port/db
                return url.split("//")[1].split(":")[0] if "//" in url else "localhost"
        except RuntimeError:
            pass
        import os
        return os.environ.get("REDIS_HOST", "localhost")

    @staticmethod
    def _get_redis_port() -> int:
        """获取Redis端口，默认6379"""
        import os
        return int(os.environ.get("REDIS_PORT", "6379"))

    @staticmethod
    def _get_redis_db() -> int:
        """获取Redis数据库编号，默认0"""
        import os
        return int(os.environ.get("REDIS_DB", "0"))

    @staticmethod
    def _get_redis_password() -> str:
        """获取Redis密码，默认为空"""
        import os
        return os.environ.get("REDIS_PASSWORD", "")

    def _stream_key(self, event_type: str) -> str:
        """
        生成Stream键名

        格式: ida:events:{event_type}
        例如: ida:events:document.uploaded
        """
        return f"{self.STREAM_PREFIX}:{event_type}"

    def _group_name(self, event_type: str, group: str) -> str:
        """
        生成消费者组名称

        格式: ida:group:{event_type}:{group_name}
        例如: ida:group:document.uploaded:doc_parser_group
        """
        return f"{self.GROUP_PREFIX}:{event_type}:{group}"

    def publish(
        self,
        event_type: EventType,
        payload: Dict[str, Any],
        source: Optional[str] = None,
    ) -> Optional[str]:
        """
        发布事件

        发布流程：
        1. 创建Event对象，生成唯一event_id
        2. 如果Redis可用，将事件写入Redis Stream（持久化）
        3. 触发内存中注册的同步处理器（即时响应）

        降级策略：
        - Redis不可用时，仍会触发同步处理器
        - 这确保即使Redis故障，事件也不会丢失（如果handler有持久化逻辑）

        Args:
            event_type: 事件类型（EventType枚举）
            payload: 事件负载数据，如 {"document_id": "xxx", "kb_id": "yyy"}
            source: 事件来源标识，如 "api.upload"、"celery.parser"

        Returns:
            Redis Stream entry ID（格式如 "1234567890123-0"），
            Redis不可用时返回None
        """
        # 创建事件对象，自动生成event_id和timestamp
        event = Event(
            event_type=event_type,
            payload=payload,
            source=source,
        )

        stream_id = None
        # 尝试写入Redis Stream
        if self._available and self._redis_client:
            if self._check_redis_health():
                try:
                    stream_key = self._stream_key(event.event_type)
                    # xadd返回Stream entry ID
                    stream_id = self._redis_client.xadd(
                        stream_key, event.to_stream_entry(),
                    )
                    logger.debug(
                        "Event published: %s -> %s (stream_id=%s)",
                        event.event_type, event.event_id, stream_id,
                    )
                except Exception as e:
                    logger.error("Event publish failed: %s - %s", event.event_type, str(e))

        # 无论Redis是否可用，都触发同步处理器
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

        使用场景：
        - 同一进程内的事件监听（如缓存失效通知）
        - 需要即时响应的事件处理
        - 不需要持久化的轻量级事件

        Args:
            event_type: 事件类型（EventType枚举或字符串）
            handler: 事件处理函数，签名: def handler(event: Event) -> None

        示例：
            def on_document_uploaded(event: Event):
                doc_id = event.payload.get("document_id")
                print(f"Document {doc_id} uploaded")

            bus.subscribe(EventType.DOCUMENT_UPLOADED, on_document_uploaded)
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
        """
        取消注册事件处理器

        从内存注册表中移除指定的处理器。
        注意：这不会影响已写入Redis Stream的事件。

        Args:
            event_type: 事件类型
            handler: 要移除的处理函数
        """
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

        使用消费者组模式确保：
        - 事件只被组内一个消费者处理（负载均衡）
        - 消费者故障时，未确认的事件可被其他消费者接管
        - 支持阻塞等待新事件

        消费流程：
        1. 确保消费者组存在（不存在则创建）
        2. 使用XREADGROUP读取未消费的事件
        3. 调用handler处理事件
        4. 使用XACK确认事件处理完成

        使用场景：
        - Celery worker消费事件
        - 独立消费者进程
        - 需要持久化和重试的事件处理

        Args:
            event_type: 事件类型（EventType枚举）
            group_name: 消费者组名称，同组内消费者共享事件
            handler: 事件处理函数，签名: def handler(event: Event) -> None
            count: 一次最多消费的事件数，默认10
            block_ms: 阻塞等待时间（毫秒），默认5000ms

        Returns:
            成功处理的事件数量，Redis不可用时返回0

        示例：
            # 在Celery worker中消费事件
            @celery.task
            def consume_upload_events():
                bus = EventBus.get_instance()
                bus.consume(
                    EventType.DOCUMENT_UPLOADED,
                    "doc_parser_group",
                    on_document_uploaded,
                )
        """
        if not self._available or not self._redis_client:
            return 0

        event_type_str = event_type.value if isinstance(event_type, EventType) else event_type
        stream_key = self._stream_key(event_type_str)
        group = self._group_name(event_type_str, group_name)

        # 确保消费者组存在
        self._ensure_consumer_group(stream_key, group)

        try:
            # XREADGROUP: 从消费者组读取未消费的事件
            # ">": 只读取未消费的新事件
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

        # 遍历所有消息并处理
        for stream_name, entries in messages:
            for entry_id, fields in entries:
                try:
                    # 解析事件
                    event = Event.from_stream_entry(fields)
                    # 调用处理器
                    handler(event)
                    # 确认事件处理完成（XACK）
                    self._redis_client.xack(stream_name, group, entry_id)
                    processed += 1
                except Exception as e:
                    # 处理失败，不确认，事件可被其他消费者重试
                    logger.error(
                        "Event handler failed: %s (entry_id=%s) - %s",
                        event_type_str, entry_id, str(e),
                    )

        return processed

    def _ensure_consumer_group(self, stream_key: str, group: str) -> None:
        """
        确保消费者组存在

        如果消费者组不存在，则创建它。
        创建参数：
        - id="0": 从Stream开头开始消费
        - mkstream=True: 如果Stream不存在则创建

        如果组已存在（BUSYGROUP错误），则忽略。
        """
        try:
            self._redis_client.xgroup_create(
                stream_key, group, id="0", mkstream=True,
            )
        except Exception as e:
            # BUSYGROUP表示组已存在，不是错误
            if "BUSYGROUP" not in str(e):
                logger.warning("Consumer group creation issue: %s - %s", group, str(e))

    def _invoke_handlers(self, event: Event) -> None:
        """
        调用内存中注册的同步处理器

        遍历指定事件类型的所有处理器并依次调用。
        单个处理器失败不影响其他处理器的执行。

        Args:
            event: 要处理的事件对象
        """
        handlers = self._handlers.get(event.event_type, [])
        for handler in handlers:
            try:
                handler(event)
            except Exception as e:
                # 记录错误但继续执行其他处理器
                logger.error(
                    "Sync event handler failed: %s -> %s - %s",
                    event.event_type, handler.__name__, str(e),
                )

    def get_pending_count(self, event_type: EventType, group_name: str) -> int:
        """
        获取消费者组中待处理的事件数量

        使用XPENDING命令查询消费者组中已读取但未确认的事件数量。
        这些事件可能正在处理中，或因消费者故障而挂起。

        Args:
            event_type: 事件类型
            group_name: 消费者组名称

        Returns:
            待处理事件数量，Redis不可用时返回0
        """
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
        """
        获取Stream中的事件数量

        使用XLEN命令查询Stream中的总事件数量。
        注意：这包括已消费和未消费的所有事件。

        Args:
            event_type: 事件类型

        Returns:
            Stream中的事件总数，Redis不可用时返回0
        """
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
        """
        检查Redis是否可用

        Returns:
            True表示Redis连接正常，False表示不可用（降级模式）
        """
        return self._available

    def shutdown(self) -> None:
        """
        关闭事件总线

        清理资源：
        1. 清空所有注册的同步处理器
        2. 关闭Redis连接
        3. 标记为不可用

        通常在应用关闭时调用。
        """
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
