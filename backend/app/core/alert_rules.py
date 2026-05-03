"""
告警规则 - Grafana告警规则定义
"""

from typing import Any, Dict, List

ALERT_RULES: List[Dict[str, Any]] = [
    {
        "name": "HighErrorRate",
        "severity": "critical",
        "expr": "rate(ida_http_requests_total{status=~\"5..\"}[5m]) / rate(ida_http_requests_total[5m]) > 0.1",
        "description": "HTTP 5xx错误率超过10%",
        "for_duration": "2m",
        "labels": {"team": "platform"},
    },
    {
        "name": "HighLatency",
        "severity": "warning",
        "expr": "histogram_quantile(0.95, rate(ida_request_duration_seconds_bucket[5m])) > 5",
        "description": "P95延迟超过5秒",
        "for_duration": "5m",
        "labels": {"team": "platform"},
    },
    {
        "name": "LLMProviderDown",
        "severity": "critical",
        "expr": "rate(ida_llm_calls_total{status=\"error\"}[5m]) / rate(ida_llm_calls_total[5m]) > 0.5",
        "description": "LLM Provider错误率超过50%",
        "for_duration": "1m",
        "labels": {"team": "ai"},
    },
    {
        "name": "HighHallucinationRate",
        "severity": "warning",
        "expr": "ida_qa_hallucination_rate > 0.2",
        "description": "幻觉率超过20%",
        "for_duration": "10m",
        "labels": {"team": "ai"},
    },
    {
        "name": "LowQAAccuracy",
        "severity": "warning",
        "expr": "ida_qa_accuracy < 0.7",
        "description": "问答准确率低于70%",
        "for_duration": "15m",
        "labels": {"team": "ai"},
    },
]
