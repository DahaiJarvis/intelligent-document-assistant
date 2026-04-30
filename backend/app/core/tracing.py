"""
OpenTelemetry 链路追踪 - RAG流水线端到端trace_id传播

核心功能：
1. 自动为每个请求生成trace_id
2. 在RAG流水线各阶段（路由/检索/重排/生成）自动创建span
3. trace_id通过响应头返回给前端，便于问题排查
4. 支持OTLP导出到Jaeger/Zipkin等后端

使用方式：
- Flask中间件自动注入trace_id
- 各模块通过get_tracer()获取tracer
- 使用@traced装饰器或with span上下文管理器
"""

import functools
import os
import uuid
from contextvars import ContextVar
from typing import Any, Callable, Dict, Optional

from app.utils.logger import logger

_trace_id_var: ContextVar[str] = ContextVar("trace_id", default="")
_span_depth_var: ContextVar[int] = ContextVar("span_depth", default=0)

_otel_available = False
_tracer = None

try:
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.resources import Resource

    _otel_available = True
except ImportError:
    pass


def init_tracing(service_name: str = "ida-backend") -> Optional[Any]:
    """
    初始化OpenTelemetry追踪

    Args:
        service_name: 服务名称

    Returns:
        Tracer实例，如果OTel不可用则返回None
    """
    global _tracer, _otel_available

    if not _otel_available:
        logger.info("OpenTelemetry not available, using lightweight tracing")
        _tracer = None
        return None

    try:
        resource = Resource.create({"service.name": service_name})

        provider = TracerProvider(resource=resource)

        otlp_endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")
        if otlp_endpoint:
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
                OTLPSpanExporter,
            )
            otlp_exporter = OTLPSpanExporter(endpoint=otlp_endpoint)
            provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
            logger.info("OTLP exporter configured: %s", otlp_endpoint)
        else:
            from opentelemetry.sdk.trace.export import ConsoleSpanExporter
            console_exporter = ConsoleSpanExporter()
            provider.add_span_processor(BatchSpanProcessor(console_exporter))
            logger.info("Console span exporter configured (no OTLP endpoint)")

        trace.set_tracer_provider(provider)
        _tracer = trace.get_tracer(service_name)
        logger.info("OpenTelemetry tracing initialized: %s", service_name)
        return _tracer

    except Exception as e:
        logger.warning("OpenTelemetry init failed: %s, falling back to lightweight", str(e))
        _otel_available = False
        _tracer = None
        return None


def get_tracer():
    """获取全局tracer实例"""
    global _tracer
    if _tracer is None and _otel_available:
        _tracer = trace.get_tracer("ida-backend")
    return _tracer


def generate_trace_id() -> str:
    """生成trace_id"""
    return uuid.uuid4().hex[:16]


def set_trace_id(trace_id: str) -> None:
    """设置当前请求的trace_id"""
    _trace_id_var.set(trace_id)


def get_trace_id() -> str:
    """获取当前请求的trace_id"""
    current = _trace_id_var.get("")
    if not current:
        current = generate_trace_id()
        _trace_id_var.set(current)
    return current


class Span:
    """
    轻量级Span - 兼容OTel和纯日志模式

    当OTel可用时创建真实span，否则仅记录日志。
    """

    def __init__(
        self,
        name: str,
        attributes: Optional[Dict[str, Any]] = None,
    ):
        self.name = name
        self.attributes = attributes or {}
        self._otel_span = None
        self._start_depth = 0

    def __enter__(self):
        self._start_depth = _span_depth_var.get(0)
        _span_depth_var.set(self._start_depth + 1)

        if _otel_available and _tracer:
            try:
                self._otel_span = _tracer.start_span(
                    self.name, attributes=self.attributes,
                )
                self._otel_span.__enter__()
            except Exception:
                self._otel_span = None

        logger.debug(
            "[%s] START %s %s",
            get_trace_id(), self.name, self.attributes,
        )
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        _span_depth_var.set(self._start_depth)

        if self._otel_span:
            try:
                if exc_type:
                    self._otel_span.set_status(
                        trace.StatusCode.ERROR if _otel_available else None,
                        str(exc_val) if exc_val else "",
                    )
                    self._otel_span.record_exception(exc_val)
                self._otel_span.__exit__(exc_type, exc_val, exc_tb)
            except Exception:
                pass

        if exc_type:
            logger.debug(
                "[%s] END %s (error: %s)",
                get_trace_id(), self.name, exc_val,
            )
        else:
            logger.debug("[%s] END %s", get_trace_id(), self.name)

    def set_attribute(self, key: str, value: Any) -> None:
        """设置span属性"""
        if self._otel_span:
            try:
                self._otel_span.set_attribute(key, value)
            except Exception:
                pass
        self.attributes[key] = value


def traced(
    name: Optional[str] = None,
    **default_attributes,
) -> Callable:
    """
    追踪装饰器 - 为函数自动创建span

    用法:
        @traced("retrieval.vector_search")
        def vector_search(self, query, top_k):
            ...

        @traced()
        def process(self):  # 自动使用函数名
            ...
    """
    def decorator(func: Callable) -> Callable:
        span_name = name or f"{func.__module__}.{func.__qualname__}"

        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            with Span(span_name, attributes=default_attributes):
                return func(*args, **kwargs)

        return wrapper
    return decorator


def add_span_event(name: str, attributes: Optional[Dict[str, Any]] = None) -> None:
    """向当前活跃span添加事件"""
    if _otel_available and _tracer:
        try:
            current_span = trace.get_current_span()
            if current_span and current_span.is_recording():
                current_span.add_event(name, attributes or {})
        except Exception:
            pass


def get_trace_info() -> Dict[str, str]:
    """获取当前追踪信息，用于响应头"""
    trace_id = get_trace_id()
    info = {"x-trace-id": trace_id}

    if _otel_available:
        try:
            current_span = trace.get_current_span()
            if current_span and current_span.is_recording():
                ctx = current_span.get_span_context()
                info["x-trace-id"] = format(ctx.trace_id, "032x")[:16]
        except Exception:
            pass

    return info
