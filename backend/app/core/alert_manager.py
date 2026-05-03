"""
告警管理器 - 告警规则评估、触发和通知

功能：
1. 定期评估告警规则
2. 告警状态管理（pending/firing/resolved）
3. 通知渠道（日志/Webhook/邮件）
4. 告警抑制和聚合
5. 告警历史记录
"""

import time
import json
import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

import requests

from app.utils.logger import logger


class AlertSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AlertState(str, Enum):
    INACTIVE = "inactive"
    PENDING = "pending"
    FIRING = "firing"
    RESOLVED = "resolved"


@dataclass
class Alert:
    """告警实例"""
    name: str
    severity: AlertSeverity
    description: str
    state: AlertState = AlertState.INACTIVE
    value: float = 0.0
    threshold: float = 0.0
    fired_at: Optional[float] = None
    resolved_at: Optional[float] = None
    labels: Dict[str, str] = field(default_factory=dict)
    annotations: Dict[str, str] = field(default_factory=dict)


@dataclass
class AlertRule:
    """告警规则"""
    name: str
    severity: AlertSeverity
    description: str
    expr: str
    threshold: float
    for_duration: float
    check_fn: Optional[Callable[[], float]] = None
    labels: Dict[str, str] = field(default_factory=dict)


class AlertManager:
    """告警管理器"""

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self._rules: Dict[str, AlertRule] = {}
        self._alerts: Dict[str, Alert] = {}
        self._notifiers: List[Callable[[Alert], None]] = []
        self._history: List[Dict[str, Any]] = []
        self._last_evaluated: float = 0
        self._evaluation_interval: float = 60
        self._init_default_rules()
        self._init_default_notifiers()

    def _init_default_rules(self) -> None:
        """初始化默认告警规则"""
        self.add_rule(AlertRule(
            name="HighErrorRate",
            severity=AlertSeverity.CRITICAL,
            description="HTTP 5xx错误率超过10%",
            expr="rate(ida_http_requests_total{status=~\"5..\"}[5m]) / rate(ida_http_requests_total[5m]) > 0.1",
            threshold=0.1,
            for_duration=120,
            check_fn=self._check_error_rate,
            labels={"team": "platform"},
        ))
        self.add_rule(AlertRule(
            name="HighLatency",
            severity=AlertSeverity.WARNING,
            description="P95延迟超过5秒",
            expr="histogram_quantile(0.95, rate(ida_request_duration_seconds_bucket[5m])) > 5",
            threshold=5.0,
            for_duration=300,
            check_fn=self._check_latency,
            labels={"team": "platform"},
        ))
        self.add_rule(AlertRule(
            name="LLMProviderDown",
            severity=AlertSeverity.CRITICAL,
            description="LLM Provider错误率超过50%",
            expr="rate(ida_llm_calls_total{status=\"error\"}[5m]) / rate(ida_llm_calls_total[5m]) > 0.5",
            threshold=0.5,
            for_duration=60,
            check_fn=self._check_llm_error_rate,
            labels={"team": "ai"},
        ))
        self.add_rule(AlertRule(
            name="HighHallucinationRate",
            severity=AlertSeverity.WARNING,
            description="幻觉率超过20%",
            expr="ida_qa_hallucination_rate > 0.2",
            threshold=0.2,
            for_duration=600,
            check_fn=self._check_hallucination_rate,
            labels={"team": "ai"},
        ))
        self.add_rule(AlertRule(
            name="LowQAAccuracy",
            severity=AlertSeverity.WARNING,
            description="问答准确率低于70%",
            expr="ida_qa_accuracy < 0.7",
            threshold=0.7,
            for_duration=900,
            check_fn=self._check_qa_accuracy,
            labels={"team": "ai"},
        ))

    def _init_default_notifiers(self) -> None:
        """初始化默认通知器"""
        self._notifiers.append(self._log_notifier)
        self._notifiers.append(self._webhook_notifier)

    def add_rule(self, rule: AlertRule) -> None:
        """添加告警规则"""
        self._rules[rule.name] = rule

    def add_notifier(self, notifier: Callable[[Alert], None]) -> None:
        """添加通知器"""
        self._notifiers.append(notifier)

    def evaluate_all(self) -> List[Alert]:
        """评估所有告警规则"""
        now = time.time()
        self._last_evaluated = now
        fired_alerts: List[Alert] = []

        for name, rule in self._rules.items():
            try:
                alert = self._evaluate_rule(rule, now)
                if alert and alert.state == AlertState.FIRING:
                    fired_alerts.append(alert)
            except Exception as e:
                logger.warning("Alert rule evaluation failed for %s: %s", name, str(e))

        return fired_alerts

    def _evaluate_rule(self, rule: AlertRule, now: float) -> Optional[Alert]:
        """评估单条告警规则"""
        if rule.check_fn is None:
            return None

        current_value = rule.check_fn()
        alert = self._alerts.get(rule.name)

        is_breaching = self._is_breaching(rule, current_value)

        if is_breaching:
            if alert is None:
                alert = Alert(
                    name=rule.name,
                    severity=rule.severity,
                    description=rule.description,
                    state=AlertState.PENDING,
                    value=current_value,
                    threshold=rule.threshold,
                    fired_at=now,
                    labels=rule.labels,
                )
                self._alerts[rule.name] = alert
            elif alert.state == AlertState.PENDING:
                pending_duration = now - (alert.fired_at or now)
                if pending_duration >= rule.for_duration:
                    alert.state = AlertState.FIRING
                    alert.value = current_value
                    self._fire_alert(alert)
            elif alert.state == AlertState.FIRING:
                alert.value = current_value
        else:
            if alert and alert.state in (AlertState.PENDING, AlertState.FIRING):
                alert.state = AlertState.RESOLVED
                alert.resolved_at = now
                self._resolve_alert(alert)

        return alert

    def _is_breaching(self, rule: AlertRule, value: float) -> bool:
        """判断当前值是否突破阈值"""
        if "accuracy" in rule.name.lower() or "rate" in rule.name.lower() and "error" not in rule.name.lower() and "hallucination" not in rule.name.lower():
            return value < rule.threshold and value > 0
        return value > rule.threshold

    def _fire_alert(self, alert: Alert) -> None:
        """触发告警通知"""
        logger.warning(
            "ALERT FIRING: [%s] %s (value=%.4f, threshold=%.4f)",
            alert.severity.value, alert.description, alert.value, alert.threshold,
        )

        self._history.append({
            "event": "firing",
            "name": alert.name,
            "severity": alert.severity.value,
            "description": alert.description,
            "value": alert.value,
            "threshold": alert.threshold,
            "timestamp": time.time(),
        })

        for notifier in self._notifiers:
            try:
                notifier(alert)
            except Exception as e:
                logger.warning("Alert notifier failed: %s", str(e))

    def _resolve_alert(self, alert: Alert) -> None:
        """告警恢复通知"""
        logger.info(
            "ALERT RESOLVED: [%s] %s",
            alert.severity.value, alert.description,
        )

        self._history.append({
            "event": "resolved",
            "name": alert.name,
            "severity": alert.severity.value,
            "description": alert.description,
            "timestamp": time.time(),
        })

    def _log_notifier(self, alert: Alert) -> None:
        """日志通知器"""
        logger.warning(
            "Alert notification: [%s] %s - value=%.4f, threshold=%.4f",
            alert.severity.value, alert.description, alert.value, alert.threshold,
        )

    def _webhook_notifier(self, alert: Alert) -> None:
        """Webhook通知器"""
        from app.utils.helpers import safe_get_env

        webhook_url = safe_get_env("ALERT_WEBHOOK_URL", "")
        if not webhook_url:
            return

        payload = {
            "alert_name": alert.name,
            "severity": alert.severity.value,
            "description": alert.description,
            "value": alert.value,
            "threshold": alert.threshold,
            "state": alert.state.value,
            "fired_at": alert.fired_at,
            "labels": alert.labels,
        }

        try:
            response = requests.post(
                webhook_url,
                json=payload,
                timeout=10,
                headers={"Content-Type": "application/json"},
            )
            if response.status_code >= 400:
                logger.warning("Webhook notification failed: status=%d", response.status_code)
        except Exception as e:
            logger.warning("Webhook notification error: %s", str(e))

    def _check_error_rate(self) -> float:
        """检查HTTP错误率"""
        try:
            from app.core.metrics import MetricsRegistry
            registry = MetricsRegistry()

            total_metric = registry.get_metric("ida_http_requests_total")
            if total_metric is None:
                return 0.0

            total_count = 0
            error_count = 0

            if hasattr(total_metric, '_values'):
                for key, value in total_metric._values.items():
                    total_count += value
                    if any(v.startswith("5") for k, v in key if k == "status"):
                        error_count += value

            return error_count / total_count if total_count > 0 else 0.0
        except Exception as e:
            logger.debug("Error rate check failed: %s", str(e))
            return 0.0

    def _check_latency(self) -> float:
        """检查P95延迟"""
        try:
            from app.core.metrics import MetricsRegistry
            registry = MetricsRegistry()

            duration_metric = registry.get_metric("ida_request_duration_seconds")
            if duration_metric is None:
                return 0.0

            if hasattr(duration_metric, '_histogram_buckets'):
                all_values = []
                for observations in duration_metric._histogram_buckets.values():
                    all_values.extend(observations)
                if all_values:
                    all_values.sort()
                    idx = int(len(all_values) * 0.95)
                    return all_values[min(idx, len(all_values) - 1)]
            return 0.0
        except Exception as e:
            logger.debug("Latency check failed: %s", str(e))
            return 0.0

    def _check_llm_error_rate(self) -> float:
        """检查LLM错误率"""
        try:
            from app.core.metrics import MetricsRegistry
            registry = MetricsRegistry()

            calls_metric = registry.get_metric("ida_llm_calls_total")
            if calls_metric is None:
                return 0.0

            total_count = 0
            error_count = 0

            if hasattr(calls_metric, '_values'):
                for key, value in calls_metric._values.items():
                    total_count += value
                    if any(v == "error" for k, v in key if k == "status"):
                        error_count += value

            return error_count / total_count if total_count > 0 else 0.0
        except Exception as e:
            logger.debug("LLM error rate check failed: %s", str(e))
            return 0.0

    def _check_hallucination_rate(self) -> float:
        """检查幻觉率"""
        try:
            from app.core.metrics import MetricsRegistry
            registry = MetricsRegistry()

            metric = registry.get_metric("ida_qa_hallucination_rate")
            if metric is None:
                return 0.0

            if hasattr(metric, '_values'):
                for value in metric._values.values():
                    return value
            return 0.0
        except Exception as e:
            logger.debug("Hallucination rate check failed: %s", str(e))
            return 0.0

    def _check_qa_accuracy(self) -> float:
        """检查问答准确率"""
        try:
            from app.core.metrics import MetricsRegistry
            registry = MetricsRegistry()

            metric = registry.get_metric("ida_qa_accuracy")
            if metric is None:
                return 1.0

            if hasattr(metric, '_values'):
                for value in metric._values.values():
                    return value
            return 1.0
        except Exception as e:
            logger.debug("QA accuracy check failed: %s", str(e))
            return 1.0

    def get_active_alerts(self) -> List[Dict[str, Any]]:
        """获取当前活跃的告警"""
        return [
            {
                "name": a.name,
                "severity": a.severity.value,
                "description": a.description,
                "state": a.state.value,
                "value": a.value,
                "threshold": a.threshold,
                "fired_at": a.fired_at,
                "labels": a.labels,
            }
            for a in self._alerts.values()
            if a.state in (AlertState.PENDING, AlertState.FIRING)
        ]

    def get_alert_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        """获取告警历史"""
        return self._history[-limit:]

    def get_rules(self) -> List[Dict[str, Any]]:
        """获取所有告警规则"""
        return [
            {
                "name": r.name,
                "severity": r.severity.value,
                "description": r.description,
                "expr": r.expr,
                "threshold": r.threshold,
                "for_duration": r.for_duration,
                "labels": r.labels,
            }
            for r in self._rules.values()
        ]
