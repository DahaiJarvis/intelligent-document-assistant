"""
Prometheus指标收集模块 - 为应用提供标准化的监控指标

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


class MetricType:
    COUNTER = "counter"
    GAUGE = "gauge"
    HISTOGRAM = "histogram"
    SUMMARY = "summary"


class Metric:
    """单个指标的数据容器"""

    def __init__(self, name: str, metric_type: str, help_text: str, labels: Optional[List[str]] = None):
        self.name = name
        self.type = metric_type
        self.help_text = help_text
        self.label_names = labels or []
        self._values: Dict[tuple, float] = {}
        self._histogram_buckets: Dict[tuple, List[float]] = {}
        self._lock = threading.Lock()

    def inc(self, value: float = 1.0, labels: Optional[Dict[str, str]] = None):
        """计数器增加"""
        key = self._label_key(labels)
        with self._lock:
            self._values[key] = self._values.get(key, 0) + value

    def set(self, value: float, labels: Optional[Dict[str, str]] = None):
        """设置仪表值"""
        key = self._label_key(labels)
        with self._lock:
            self._values[key] = value

    def observe(self, value: float, labels: Optional[Dict[str, str]] = None):
        """记录直方图观测值"""
        key = self._label_key(labels)
        with self._lock:
            if key not in self._histogram_buckets:
                self._histogram_buckets[key] = []
            self._histogram_buckets[key].append(value)

    def _label_key(self, labels: Optional[Dict[str, str]]) -> tuple:
        if not labels:
            return ()
        return tuple(sorted(labels.items()))

    def format_prometheus(self) -> str:
        """格式化为Prometheus文本格式"""
        lines = [f"# HELP {self.name} {self.help_text}"]
        lines.append(f"# TYPE {self.name} {self.type}")

        if self.type == MetricType.HISTOGRAM:
            default_buckets = [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
            for key, observations in self._histogram_buckets.items():
                label_str = self._format_labels(key)
                count = len(observations)
                total = sum(observations)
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


class MetricsRegistry:
    """
    指标注册中心 - 管理所有指标的生命周期

    单例模式，确保全局唯一的指标注册中心。
    """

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
        """注册默认的应用指标"""
        self.counter(
            "ida_http_requests_total",
            "Total number of HTTP requests",
            labels=["method", "endpoint", "status"],
        )
        self.histogram(
            "ida_http_request_duration_seconds",
            "HTTP request duration in seconds",
            labels=["method", "endpoint"],
        )
        self.counter(
            "ida_llm_calls_total",
            "Total number of LLM API calls",
            labels=["model", "provider", "status"],
        )
        self.counter(
            "ida_llm_tokens_total",
            "Total number of LLM tokens consumed",
            labels=["model", "provider", "type"],
        )
        self.histogram(
            "ida_llm_call_duration_seconds",
            "LLM API call duration in seconds",
            labels=["model", "provider"],
        )
        self.counter(
            "ida_documents_processed_total",
            "Total number of documents processed",
            labels=["file_type", "status"],
        )
        self.histogram(
            "ida_document_parse_duration_seconds",
            "Document parsing duration in seconds",
            labels=["file_type", "parser"],
        )
        self.gauge(
            "ida_active_users",
            "Number of currently active users",
        )
        self.gauge(
            "ida_knowledge_bases_total",
            "Total number of knowledge bases",
        )
        self.gauge(
            "ida_documents_total",
            "Total number of documents",
        )
        self.counter(
            "ida_workflow_executions_total",
            "Total number of workflow executions",
            labels=["workflow_id", "status"],
        )
        self.histogram(
            "ida_workflow_execution_duration_seconds",
            "Workflow execution duration in seconds",
            labels=["workflow_id"],
        )

        self.histogram(
            "ida_qa_quality_score",
            "QA answer quality score distribution",
            labels=["level", "kb_id"],
        )
        self.counter(
            "ida_qa_hallucination_total",
            "Total hallucination detections",
            labels=["severity"],
        )
        self.counter(
            "ida_qa_safety_block_total",
            "Total answers blocked by safety check",
            labels=["category"],
        )
        self.counter(
            "ida_qa_feedback_total",
            "Total user feedback",
            labels=["type", "reason"],
        )
        self.histogram(
            "ida_qa_eval_duration_seconds",
            "Quality evaluation duration",
            labels=["method"],
        )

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
        """收集所有指标并格式化为Prometheus文本格式"""
        lines = []
        for metric in self._metrics.values():
            lines.append(metric.format_prometheus())
        return "\n".join(lines) + "\n"


class MetricsMiddleware:
    """
    Flask中间件 - 自动收集HTTP请求指标

    在每个请求前后自动记录请求计数和延迟。
    """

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
    """记录LLM调用指标"""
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
    """记录文档解析指标"""
    registry = MetricsRegistry()

    docs_metric = registry.get_metric("ida_documents_processed_total")
    if docs_metric:
        docs_metric.inc(labels={"file_type": file_type, "status": status})

    parse_duration = registry.get_metric("ida_document_parse_duration_seconds")
    if parse_duration:
        parse_duration.observe(duration, labels={"file_type": file_type, "parser": parser})


def update_system_gauges():
    """更新系统资源指标"""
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
    """记录质量评估指标"""
    registry = MetricsRegistry()

    score_metric = registry.get_metric("ida_qa_quality_score")
    if score_metric:
        score_metric.observe(duration, labels={"level": level, "kb_id": kb_id})

    eval_duration = registry.get_metric("ida_qa_eval_duration_seconds")
    if eval_duration:
        eval_duration.observe(duration, labels={"method": method})


def record_safety_block(category: str):
    """记录安全拦截指标"""
    registry = MetricsRegistry()
    metric = registry.get_metric("ida_qa_safety_block_total")
    if metric:
        metric.inc(labels={"category": category})


def record_qa_feedback(feedback_type: str, reason: str = ""):
    """记录用户反馈指标"""
    registry = MetricsRegistry()
    metric = registry.get_metric("ida_qa_feedback_total")
    if metric:
        metric.inc(labels={"type": feedback_type, "reason": reason})
