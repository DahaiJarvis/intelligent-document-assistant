"""
Prometheus指标收集模块 - 基于prometheus_client标准库

指标体系设计：
    1. HTTP请求指标：请求总数、延迟、错误率
    2. LLM调用指标：Token消耗、调用延迟、模型分布
    3. 文档处理指标：解析耗时、分块数量、索引构建耗时
    4. 系统资源指标：CPU、内存、磁盘使用

指标命名规范（遵循Prometheus最佳实践）：
    - 应用前缀：ida_
    - 单位后缀：_seconds/_bytes/_total
    - 标签（Labels）：method/path/status/model

暴露方式：
    通过 /metrics 端点暴露Prometheus格式的指标数据，
    Grafana通过Prometheus数据源抓取并可视化。
"""

import time
import threading
from typing import Dict, List, Optional

from app.utils.logger import logger

try:
    import prometheus_client
    from prometheus_client import (
        Counter,
        Gauge,
        Histogram,
        Summary,
        CollectorRegistry,
        generate_latest as _prom_generate_latest,
        REGISTRY as _DEFAULT_REGISTRY,
    )
    _PROMETHEUS_AVAILABLE = True
except ImportError:
    _PROMETHEUS_AVAILABLE = False
    logger.warning("prometheus_client not installed, metrics will use in-memory fallback")


if _PROMETHEUS_AVAILABLE:

    _REGISTRY = CollectorRegistry()

    def _counter(name: str, help_text: str, labels: Optional[List[str]] = None) -> Counter:
        return Counter(name, help_text, labels or [], registry=_REGISTRY)

    def _gauge(name: str, help_text: str, labels: Optional[List[str]] = None) -> Gauge:
        return Gauge(name, help_text, labels or [], registry=_REGISTRY)

    def _histogram(name: str, help_text: str, labels: Optional[List[str]] = None) -> Histogram:
        return Histogram(name, help_text, labels or [], registry=_REGISTRY)

    def _summary(name: str, help_text: str, labels: Optional[List[str]] = None) -> Summary:
        return Summary(name, help_text, labels or [], registry=_REGISTRY)

    class _MetricsRegistry:
        """基于prometheus_client的指标注册中心"""

        _instance = None
        _lock = threading.Lock()

        def __new__(cls):
            if cls._instance is None:
                with cls._lock:
                    if cls._instance is None:
                        cls._instance = super().__new__(cls)
                        cls._instance._metrics = {}
                        cls._instance._init_default_metrics()
            return cls._instance

        def _init_default_metrics(self):
            self.counter("ida_http_requests_total", "Total number of HTTP requests", labels=["method", "endpoint", "status"])
            self.histogram("ida_http_request_duration_seconds", "HTTP request duration in seconds", labels=["method", "endpoint"])
            self.counter("ida_llm_calls_total", "Total number of LLM API calls", labels=["model", "provider", "status"])
            self.counter("ida_llm_tokens_total", "Total number of LLM tokens consumed", labels=["model", "provider", "type"])
            self.histogram("ida_llm_call_duration_seconds", "LLM API call duration in seconds", labels=["model", "provider"])
            self.counter("ida_documents_processed_total", "Total number of documents processed", labels=["file_type", "status"])
            self.histogram("ida_document_parse_duration_seconds", "Document parsing duration in seconds", labels=["file_type", "parser"])
            self.gauge("ida_active_users", "Number of currently active users")
            self.gauge("ida_knowledge_bases_total", "Total number of knowledge bases")
            self.gauge("ida_documents_total", "Total number of documents")
            self.counter("ida_workflow_executions_total", "Total number of workflow executions", labels=["workflow_id", "status"])
            self.histogram("ida_workflow_execution_duration_seconds", "Workflow execution duration in seconds", labels=["workflow_id"])
            self.histogram("ida_qa_quality_score", "QA answer quality score distribution", labels=["level", "kb_id"])
            self.counter("ida_qa_hallucination_total", "Total hallucination detections", labels=["severity"])
            self.counter("ida_qa_safety_block_total", "Total answers blocked by safety check", labels=["category"])
            self.counter("ida_qa_feedback_total", "Total user feedback", labels=["type", "reason"])
            self.histogram("ida_qa_eval_duration_seconds", "Quality evaluation duration", labels=["method"])

        def counter(self, name: str, help_text: str, labels: Optional[List[str]] = None) -> Counter:
            if name not in self._metrics:
                self._metrics[name] = _counter(name, help_text, labels)
            return self._metrics[name]

        def gauge(self, name: str, help_text: str, labels: Optional[List[str]] = None) -> Gauge:
            if name not in self._metrics:
                self._metrics[name] = _gauge(name, help_text, labels)
            return self._metrics[name]

        def histogram(self, name: str, help_text: str, labels: Optional[List[str]] = None) -> Histogram:
            if name not in self._metrics:
                self._metrics[name] = _histogram(name, help_text, labels)
            return self._metrics[name]

        def get_metric(self, name: str):
            return self._metrics.get(name)

        def collect(self) -> str:
            return _prom_generate_latest(_REGISTRY).decode("utf-8")

    MetricsRegistry = _MetricsRegistry

    class MetricsMiddleware:
        """Flask中间件 - 自动收集HTTP请求指标"""

        def __init__(self, app=None):
            self._registry = MetricsRegistry()
            if app:
                self.init_app(app)

        def init_app(self, app):
            app.before_request(self._before_request)
            app.after_request(self._after_request)

        def _before_request(self):
            from flask import g
            g._metrics_start_time = time.time()

        def _after_request(self, response):
            from flask import g, request

            start_time = getattr(g, "_metrics_start_time", None)
            if start_time is None:
                return response

            duration = time.time() - start_time
            endpoint = request.endpoint or "unknown"
            method = request.method
            status = response.status_code

            http_requests = self._registry.get_metric("ida_http_requests_total")
            if http_requests:
                http_requests.labels(method=method, endpoint=endpoint, status=str(status)).inc()

            http_duration = self._registry.get_metric("ida_http_request_duration_seconds")
            if http_duration:
                http_duration.labels(method=method, endpoint=endpoint).observe(duration)

            return response

    def record_llm_call(model: str, provider: str, duration: float, tokens: int, status: str = "success"):
        registry = MetricsRegistry()

        calls_metric = registry.get_metric("ida_llm_calls_total")
        if calls_metric:
            calls_metric.labels(model=model, provider=provider, status=status).inc()

        tokens_metric = registry.get_metric("ida_llm_tokens_total")
        if tokens_metric:
            tokens_metric.labels(model=model, provider=provider, type="total").inc(float(tokens))

        duration_metric = registry.get_metric("ida_llm_call_duration_seconds")
        if duration_metric:
            duration_metric.labels(model=model, provider=provider).observe(duration)

    def record_document_parse(file_type: str, parser: str, duration: float, status: str = "success"):
        registry = MetricsRegistry()

        docs_metric = registry.get_metric("ida_documents_processed_total")
        if docs_metric:
            docs_metric.labels(file_type=file_type, status=status).inc()

        parse_duration = registry.get_metric("ida_document_parse_duration_seconds")
        if parse_duration:
            parse_duration.labels(file_type=file_type, parser=parser).observe(duration)

    def update_system_gauges():
        registry = MetricsRegistry()

        try:
            from app.models.knowledge_base import KnowledgeBase
            from app.models.document import Document
            from app.extensions import db
            kb_count = db.session.query(KnowledgeBase).count()
            doc_count = db.session.query(Document).count()

            kb_gauge = registry.get_metric("ida_knowledge_bases_total")
            if kb_gauge:
                kb_gauge.set(float(kb_count))

            doc_gauge = registry.get_metric("ida_documents_total")
            if doc_gauge:
                doc_gauge.set(float(doc_count))
        except Exception as e:
            logger.warning("Failed to update system gauges: %s", str(e))

    def record_quality_eval(method: str, duration: float, level: str, kb_id: str = ""):
        registry = MetricsRegistry()

        score_metric = registry.get_metric("ida_qa_quality_score")
        if score_metric:
            score_metric.labels(level=level, kb_id=kb_id).observe(duration)

        eval_duration = registry.get_metric("ida_qa_eval_duration_seconds")
        if eval_duration:
            eval_duration.labels(method=method).observe(duration)

    def record_safety_block(category: str):
        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_safety_block_total")
        if metric:
            metric.labels(category=category).inc()

    def record_qa_feedback(feedback_type: str, reason: str = ""):
        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_feedback_total")
        if metric:
            metric.labels(type=feedback_type, reason=reason).inc()

    _registry = MetricsRegistry()

    REQUEST_DURATION_HISTOGRAM = _registry.histogram(
        "ida_request_duration_seconds",
        "Request duration in seconds",
        labels=["endpoint", "method", "status_code"],
    )

    LLM_CALL_DURATION = _registry.histogram(
        "ida_llm_call_duration_seconds",
        "LLM call duration in seconds",
        labels=["provider", "model"],
    )

    RETRIEVAL_DURATION = _registry.histogram(
        "ida_retrieval_duration_seconds",
        "Retrieval duration in seconds",
        labels=["strategy", "knowledge_base_id"],
    )

    EMBEDDING_BATCH_SIZE = _registry.histogram(
        "ida_embedding_batch_size",
        "Embedding batch size distribution",
    )

    LLM_CONCURRENCY_GAUGE = _registry.gauge(
        "ida_llm_concurrency",
        "Current LLM concurrent calls",
    )

    QA_QUERY_TOTAL = _registry.counter(
        "ida_qa_query_total",
        "Total QA queries",
        labels=["intent", "route_type", "knowledge_base_id"],
    )

    QA_QUERY_DURATION = _registry.histogram(
        "ida_qa_query_duration_seconds",
        "QA query duration in seconds",
        labels=["intent", "route_type"],
    )

    QA_ACCURACY = _registry.gauge(
        "ida_qa_accuracy",
        "QA accuracy score",
        labels=["knowledge_base_id"],
    )

    QA_FAITHFULNESS = _registry.gauge(
        "ida_qa_faithfulness",
        "QA faithfulness score",
        labels=["knowledge_base_id"],
    )

    QA_HALLUCINATION_RATE = _registry.gauge(
        "ida_qa_hallucination_rate",
        "QA hallucination rate",
        labels=["knowledge_base_id"],
    )

    QA_THUMBS_UP_RATE = _registry.gauge(
        "ida_qa_thumbs_up_rate",
        "QA thumbs up rate",
        labels=["knowledge_base_id"],
    )

    LLM_CALL_TOTAL = _registry.counter(
        "ida_llm_call_total",
        "Total LLM calls",
        labels=["provider", "model", "status"],
    )

    LLM_TOKEN_USAGE = _registry.counter(
        "ida_llm_token_usage_total",
        "Total LLM token usage",
        labels=["provider", "model", "type"],
    )

    KB_HIT_RATE = _registry.gauge(
        "ida_kb_hit_rate",
        "Knowledge base hit rate",
        labels=["knowledge_base_id"],
    )

    ACTIVE_USERS_DAILY = _registry.gauge(
        "ida_active_users_daily",
        "Daily active users",
    )

    DOCUMENT_UPLOAD_TOTAL = _registry.counter(
        "ida_document_upload_total",
        "Total document uploads",
        labels=["file_type", "status"],
    )

    def generate_latest():
        return _registry.collect()

else:

    class MetricType:
        COUNTER = "counter"
        GAUGE = "gauge"
        HISTOGRAM = "histogram"
        SUMMARY = "summary"

    class Metric:
        """单个指标的数据容器（内存回退实现）"""

        def __init__(self, name: str, metric_type: str, help_text: str, labels: Optional[List[str]] = None):
            self.name = name
            self.type = metric_type
            self.help_text = help_text
            self.label_names = labels or []
            self._values: Dict[tuple, float] = {}
            self._histogram_buckets: Dict[tuple, List[float]] = {}
            self._lock = threading.Lock()

        def inc(self, value: float = 1.0, labels: Optional[Dict[str, str]] = None):
            key = self._label_key(labels)
            with self._lock:
                self._values[key] = self._values.get(key, 0) + value

        def set(self, value: float, labels: Optional[Dict[str, str]] = None):
            key = self._label_key(labels)
            with self._lock:
                self._values[key] = value

        def observe(self, value: float, labels: Optional[Dict[str, str]] = None):
            key = self._label_key(labels)
            with self._lock:
                if key not in self._histogram_buckets:
                    self._histogram_buckets[key] = []
                self._histogram_buckets[key].append(value)

        def labels(self, **kwargs):
            self._current_labels = kwargs
            return self

        def _label_key(self, labels: Optional[Dict[str, str]]) -> tuple:
            if not labels:
                return ()
            return tuple(sorted(labels.items()))

        def format_prometheus(self) -> str:
            lines = [f"# HELP {self.name} {self.help_text}"]
            lines.append(f"# TYPE {self.name} {self.type}")

            if self.type == MetricType.HISTOGRAM:
                default_buckets = [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
                for key, observations in self._histogram_buckets.items():
                    label_str = self._format_labels(key)
                    count = len(observations)
                    sum_val = sum(observations)

                    for bucket in default_buckets:
                        bucket_count = sum(1 for o in observations if o <= bucket)
                        bucket_label = self._format_labels(key, {"le": str(bucket)})
                        lines.append(f'{self.name}_bucket{bucket_label} {bucket_count}')

                    inf_label = self._format_labels(key, {"le": "+Inf"})
                    lines.append(f'{self.name}_bucket{inf_label} {count}')
                    lines.append(f'{self.name}_sum{label_str} {sum_val}')
                    lines.append(f'{self.name}_count{label_str} {count}')
            else:
                for key, value in self._values.items():
                    label_str = self._format_labels(key)
                    lines.append(f"{self.name}{label_str} {value}")

            return "\n".join(lines)

        def _format_labels(self, key: tuple, extra: Optional[Dict[str, str]] = None) -> str:
            labels = dict(key)
            if extra:
                labels.update(extra)
            if not labels:
                return ""
            parts = [f'{k}="{v}"' for k, v in sorted(labels.items())]
            return "{" + ",".join(parts) + "}"

    class _FallbackMetricsRegistry:
        """内存回退指标注册中心"""

        _instance = None
        _lock = threading.Lock()

        def __new__(cls):
            if cls._instance is None:
                with cls._lock:
                    if cls._instance is None:
                        cls._instance = super().__new__(cls)
                        cls._instance._metrics = {}
                        cls._instance._init_default_metrics()
            return cls._instance

        def _init_default_metrics(self):
            self.counter("ida_http_requests_total", "Total number of HTTP requests", labels=["method", "endpoint", "status"])
            self.histogram("ida_http_request_duration_seconds", "HTTP request duration in seconds", labels=["method", "endpoint"])
            self.counter("ida_llm_calls_total", "Total number of LLM API calls", labels=["model", "provider", "status"])
            self.counter("ida_llm_tokens_total", "Total number of LLM tokens consumed", labels=["model", "provider", "type"])
            self.histogram("ida_llm_call_duration_seconds", "LLM API call duration in seconds", labels=["model", "provider"])
            self.counter("ida_documents_processed_total", "Total number of documents processed", labels=["file_type", "status"])
            self.histogram("ida_document_parse_duration_seconds", "Document parsing duration in seconds", labels=["file_type", "parser"])
            self.gauge("ida_active_users", "Number of currently active users")
            self.gauge("ida_knowledge_bases_total", "Total number of knowledge bases")
            self.gauge("ida_documents_total", "Total number of documents")
            self.counter("ida_workflow_executions_total", "Total number of workflow executions", labels=["workflow_id", "status"])
            self.histogram("ida_workflow_execution_duration_seconds", "Workflow execution duration in seconds", labels=["workflow_id"])
            self.histogram("ida_qa_quality_score", "QA answer quality score distribution", labels=["level", "kb_id"])
            self.counter("ida_qa_hallucination_total", "Total hallucination detections", labels=["severity"])
            self.counter("ida_qa_safety_block_total", "Total answers blocked by safety check", labels=["category"])
            self.counter("ida_qa_feedback_total", "Total user feedback", labels=["type", "reason"])
            self.histogram("ida_qa_eval_duration_seconds", "Quality evaluation duration", labels=["method"])

        def counter(self, name: str, help_text: str, labels: Optional[List[str]] = None) -> Metric:
            if name not in self._metrics:
                self._metrics[name] = Metric(name, MetricType.COUNTER, help_text, labels)
            return self._metrics[name]

        def gauge(self, name: str, help_text: str, labels: Optional[List[str]] = None) -> Metric:
            if name not in self._metrics:
                self._metrics[name] = Metric(name, MetricType.GAUGE, help_text, labels)
            return self._metrics[name]

        def histogram(self, name: str, help_text: str, labels: Optional[List[str]] = None) -> Metric:
            if name not in self._metrics:
                self._metrics[name] = Metric(name, MetricType.HISTOGRAM, help_text, labels)
            return self._metrics[name]

        def get_metric(self, name: str) -> Optional[Metric]:
            return self._metrics.get(name)

        def collect(self) -> str:
            lines = []
            for metric in self._metrics.values():
                lines.append(metric.format_prometheus())
            return "\n".join(lines) + "\n"

    MetricsRegistry = _FallbackMetricsRegistry

    class MetricsMiddleware:
        """Flask中间件 - 自动收集HTTP请求指标（内存回退）"""

        def __init__(self, app=None):
            self._registry = MetricsRegistry()
            if app:
                self.init_app(app)

        def init_app(self, app):
            app.before_request(self._before_request)
            app.after_request(self._after_request)

        def _before_request(self):
            from flask import g
            g._metrics_start_time = time.time()

        def _after_request(self, response):
            from flask import g, request

            start_time = getattr(g, "_metrics_start_time", None)
            if start_time is None:
                return response

            duration = time.time() - start_time
            endpoint = request.endpoint or "unknown"
            method = request.method
            status = response.status_code

            http_requests = self._registry.get_metric("ida_http_requests_total")
            if http_requests:
                http_requests.inc(labels={"method": method, "endpoint": endpoint, "status": str(status)})

            http_duration = self._registry.get_metric("ida_http_request_duration_seconds")
            if http_duration:
                http_duration.observe(duration, labels={"method": method, "endpoint": endpoint})

            return response

    def record_llm_call(model: str, provider: str, duration: float, tokens: int, status: str = "success"):
        registry = MetricsRegistry()

        calls_metric = registry.get_metric("ida_llm_calls_total")
        if calls_metric:
            calls_metric.inc(labels={"model": model, "provider": provider, "status": status})

        tokens_metric = registry.get_metric("ida_llm_tokens_total")
        if tokens_metric:
            tokens_metric.inc(float(tokens), labels={"model": model, "provider": provider, "type": "total"})

        duration_metric = registry.get_metric("ida_llm_call_duration_seconds")
        if duration_metric:
            duration_metric.observe(duration, labels={"model": model, "provider": provider})

    def record_document_parse(file_type: str, parser: str, duration: float, status: str = "success"):
        registry = MetricsRegistry()

        docs_metric = registry.get_metric("ida_documents_processed_total")
        if docs_metric:
            docs_metric.inc(labels={"file_type": file_type, "status": status})

        parse_duration = registry.get_metric("ida_document_parse_duration_seconds")
        if parse_duration:
            parse_duration.observe(duration, labels={"file_type": file_type, "parser": parser})

    def update_system_gauges():
        registry = MetricsRegistry()

        try:
            from app.models.knowledge_base import KnowledgeBase
            from app.models.document import Document
            from app.extensions import db
            kb_count = db.session.query(KnowledgeBase).count()
            doc_count = db.session.query(Document).count()

            kb_gauge = registry.get_metric("ida_knowledge_bases_total")
            if kb_gauge:
                kb_gauge.set(float(kb_count))

            doc_gauge = registry.get_metric("ida_documents_total")
            if doc_gauge:
                doc_gauge.set(float(doc_count))
        except Exception as e:
            logger.warning("Failed to update system gauges: %s", str(e))

    def record_quality_eval(method: str, duration: float, level: str, kb_id: str = ""):
        registry = MetricsRegistry()

        score_metric = registry.get_metric("ida_qa_quality_score")
        if score_metric:
            score_metric.observe(duration, labels={"level": level, "kb_id": kb_id})

        eval_duration = registry.get_metric("ida_qa_eval_duration_seconds")
        if eval_duration:
            eval_duration.observe(duration, labels={"method": method})

    def record_safety_block(category: str):
        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_safety_block_total")
        if metric:
            metric.inc(labels={"category": category})

    def record_qa_feedback(feedback_type: str, reason: str = ""):
        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_feedback_total")
        if metric:
            metric.inc(labels={"type": feedback_type, "reason": reason})

    _registry = MetricsRegistry()

    REQUEST_DURATION_HISTOGRAM = _registry.histogram(
        "ida_request_duration_seconds",
        "Request duration in seconds",
        labels=["endpoint", "method", "status_code"],
    )

    LLM_CALL_DURATION = _registry.histogram(
        "ida_llm_call_duration_seconds",
        "LLM call duration in seconds",
        labels=["provider", "model"],
    )

    RETRIEVAL_DURATION = _registry.histogram(
        "ida_retrieval_duration_seconds",
        "Retrieval duration in seconds",
        labels=["strategy", "knowledge_base_id"],
    )

    EMBEDDING_BATCH_SIZE = _registry.histogram(
        "ida_embedding_batch_size",
        "Embedding batch size distribution",
    )

    LLM_CONCURRENCY_GAUGE = _registry.gauge(
        "ida_llm_concurrency",
        "Current LLM concurrent calls",
    )

    QA_QUERY_TOTAL = _registry.counter(
        "ida_qa_query_total",
        "Total QA queries",
        labels=["intent", "route_type", "knowledge_base_id"],
    )

    QA_QUERY_DURATION = _registry.histogram(
        "ida_qa_query_duration_seconds",
        "QA query duration in seconds",
        labels=["intent", "route_type"],
    )

    QA_ACCURACY = _registry.gauge(
        "ida_qa_accuracy",
        "QA accuracy score",
        labels=["knowledge_base_id"],
    )

    QA_FAITHFULNESS = _registry.gauge(
        "ida_qa_faithfulness",
        "QA faithfulness score",
        labels=["knowledge_base_id"],
    )

    QA_HALLUCINATION_RATE = _registry.gauge(
        "ida_qa_hallucination_rate",
        "QA hallucination rate",
        labels=["knowledge_base_id"],
    )

    QA_THUMBS_UP_RATE = _registry.gauge(
        "ida_qa_thumbs_up_rate",
        "QA thumbs up rate",
        labels=["knowledge_base_id"],
    )

    LLM_CALL_TOTAL = _registry.counter(
        "ida_llm_call_total",
        "Total LLM calls",
        labels=["provider", "model", "status"],
    )

    LLM_TOKEN_USAGE = _registry.counter(
        "ida_llm_token_usage_total",
        "Total LLM token usage",
        labels=["provider", "model", "type"],
    )

    KB_HIT_RATE = _registry.gauge(
        "ida_kb_hit_rate",
        "Knowledge base hit rate",
        labels=["knowledge_base_id"],
    )

    ACTIVE_USERS_DAILY = _registry.gauge(
        "ida_active_users_daily",
        "Daily active users",
    )

    DOCUMENT_UPLOAD_TOTAL = _registry.counter(
        "ida_document_upload_total",
        "Total document uploads",
        labels=["file_type", "status"],
    )

    def generate_latest():
        return _registry.collect()
