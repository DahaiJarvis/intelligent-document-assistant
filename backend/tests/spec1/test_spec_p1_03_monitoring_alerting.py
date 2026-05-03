"""
SPEC-P1-03: 监控告警与业务指标 - TDD测试

测试目标:
1. prometheus_client标准集成
2. 业务指标体系
3. Grafana告警规则
4. LLM调用审计日志
5. 用户行为分析

TDD阶段: Red
"""

import pytest
from unittest.mock import MagicMock, patch
from typing import Dict, Any


# ============================================================
# 1. prometheus_client标准集成测试
# ============================================================

class TestPrometheusClientIntegration:
    """测试prometheus_client标准库集成"""

    def test_qa_query_total_counter(self):
        """应存在问答查询总数计数器"""
        from app.core.metrics import QA_QUERY_TOTAL
        assert QA_QUERY_TOTAL is not None

    def test_qa_query_duration_histogram(self):
        """应存在查询耗时直方图"""
        from app.core.metrics import QA_QUERY_DURATION
        assert QA_QUERY_DURATION is not None

    def test_qa_accuracy_gauge(self):
        """应存在问答准确率仪表"""
        from app.core.metrics import QA_ACCURACY
        assert QA_ACCURACY is not None

    def test_qa_faithfulness_gauge(self):
        """应存在回答忠实度仪表"""
        from app.core.metrics import QA_FAITHFULNESS
        assert QA_FAITHFULNESS is not None

    def test_qa_hallucination_rate_gauge(self):
        """应存在幻觉率仪表"""
        from app.core.metrics import QA_HALLUCINATION_RATE
        assert QA_HALLUCINATION_RATE is not None

    def test_qa_thumbs_up_rate_gauge(self):
        """应存在点赞率仪表"""
        from app.core.metrics import QA_THUMBS_UP_RATE
        assert QA_THUMBS_UP_RATE is not None

    def test_llm_call_total_counter(self):
        """应存在LLM调用总数计数器"""
        from app.core.metrics import LLM_CALL_TOTAL
        assert LLM_CALL_TOTAL is not None

    def test_llm_token_usage_counter(self):
        """应存在Token消耗计数器"""
        from app.core.metrics import LLM_TOKEN_USAGE
        assert LLM_TOKEN_USAGE is not None

    def test_kb_hit_rate_gauge(self):
        """应存在知识库命中率仪表"""
        from app.core.metrics import KB_HIT_RATE
        assert KB_HIT_RATE is not None

    def test_active_users_daily_gauge(self):
        """应存在日活跃用户数仪表"""
        from app.core.metrics import ACTIVE_USERS_DAILY
        assert ACTIVE_USERS_DAILY is not None

    def test_document_upload_total_counter(self):
        """应存在文档上传总数计数器"""
        from app.core.metrics import DOCUMENT_UPLOAD_TOTAL
        assert DOCUMENT_UPLOAD_TOTAL is not None

    def test_metrics_endpoint_format(self):
        """指标端点应输出Prometheus格式"""
        from app.core.metrics import generate_latest
        output = generate_latest()
        assert isinstance(output, (str, bytes))
        if isinstance(output, bytes):
            output = output.decode("utf-8")
        assert "ida_" in output or "HELP" in output or output == ""

    def test_counter_increment(self):
        """计数器应可递增"""
        from app.core.metrics import QA_QUERY_TOTAL
        QA_QUERY_TOTAL.inc(labels={"intent": "knowledge_qa", "route_type": "rag", "knowledge_base_id": "kb_001"})

    def test_gauge_set(self):
        """仪表应可设值"""
        from app.core.metrics import QA_ACCURACY
        QA_ACCURACY.set(0.85, labels={"knowledge_base_id": "kb_001"})

    def test_histogram_observe(self):
        """直方图应可观测"""
        from app.core.metrics import QA_QUERY_DURATION
        QA_QUERY_DURATION.observe(1.5, labels={"intent": "knowledge_qa", "route_type": "rag"})


# ============================================================
# 2. Grafana告警规则测试
# ============================================================

class TestGrafanaAlertRules:
    """测试Grafana告警规则配置"""

    def test_alert_rules_file_exists(self):
        """告警规则配置文件应存在"""
        import os
        alert_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "deploy", "grafana", "alerts"
        )
        if os.path.exists(os.path.dirname(alert_dir)):
            assert os.path.exists(alert_dir), "缺少Grafana告警规则目录"

    def test_high_error_rate_alert_rule(self):
        """应配置高错误率告警"""
        from app.core.alert_rules import ALERT_RULES

        rule = next((r for r in ALERT_RULES if r["name"] == "HighErrorRate"), None)
        assert rule is not None
        assert rule["severity"] == "critical"
        assert "0.1" in rule["expr"] or "10%" in rule["description"]

    def test_high_latency_alert_rule(self):
        """应配置高延迟告警"""
        from app.core.alert_rules import ALERT_RULES

        rule = next((r for r in ALERT_RULES if r["name"] == "HighLatency"), None)
        assert rule is not None
        assert rule["severity"] in ("warning", "critical")

    def test_llm_provider_down_alert_rule(self):
        """应配置LLM Provider不可用告警"""
        from app.core.alert_rules import ALERT_RULES

        rule = next((r for r in ALERT_RULES if r["name"] == "LLMProviderDown"), None)
        assert rule is not None
        assert rule["severity"] == "critical"

    def test_high_hallucination_rate_alert_rule(self):
        """应配置高幻觉率告警"""
        from app.core.alert_rules import ALERT_RULES

        rule = next((r for r in ALERT_RULES if r["name"] == "HighHallucinationRate"), None)
        assert rule is not None

    def test_low_qa_accuracy_alert_rule(self):
        """应配置低准确率告警"""
        from app.core.alert_rules import ALERT_RULES

        rule = next((r for r in ALERT_RULES if r["name"] == "LowQAAccuracy"), None)
        assert rule is not None


# ============================================================
# 3. LLM调用审计日志测试
# ============================================================

class TestLLMAuditLogger:
    """测试LLM调用审计日志"""

    def test_log_call_records_required_fields(self):
        """审计日志应记录必要字段"""
        from app.core.llm_audit_logger import LLMAuditLogger

        logger = LLMAuditLogger()
        log_entry = logger.log_call(
            request_id="req_001",
            user_id="user_001",
            provider="dashscope",
            model="qwen-plus",
            prompt="什么是机器学习？",
            completion="机器学习是AI的分支",
            token_usage={"input": 20, "output": 30},
            duration_ms=1500,
            status="success",
        )
        assert log_entry is not None
        assert log_entry["request_id"] == "req_001"
        assert log_entry["provider"] == "dashscope"
        assert log_entry["status"] == "success"

    def test_log_call_stores_prompt_hash_not_plaintext(self):
        """审计日志应存储prompt哈希而非原文"""
        from app.core.llm_audit_logger import LLMAuditLogger

        logger = LLMAuditLogger()
        log_entry = logger.log_call(
            request_id="req_002",
            user_id="user_001",
            provider="dashscope",
            model="qwen-plus",
            prompt="敏感内容不应明文存储",
            completion="回答内容",
            token_usage={"input": 10, "output": 20},
            duration_ms=1000,
            status="success",
        )
        assert "prompt_hash" in log_entry
        assert log_entry.get("prompt") is None or log_entry.get("prompt") != "敏感内容不应明文存储"

    def test_log_call_records_error_status(self):
        """审计日志应记录错误状态"""
        from app.core.llm_audit_logger import LLMAuditLogger

        logger = LLMAuditLogger()
        log_entry = logger.log_call(
            request_id="req_003",
            user_id="user_001",
            provider="dashscope",
            model="qwen-plus",
            prompt="测试",
            completion="",
            token_usage={"input": 0, "output": 0},
            duration_ms=5000,
            status="timeout",
            error_message="request timed out after 30s",
        )
        assert log_entry["status"] == "timeout"
        assert log_entry["error_message"] is not None


# ============================================================
# 4. 用户行为分析测试
# ============================================================

class TestUserBehaviorAnalyzer:
    """测试用户行为分析"""

    def test_record_query(self):
        """应记录用户查询行为"""
        from app.core.user_behavior_analyzer import UserBehaviorAnalyzer

        analyzer = UserBehaviorAnalyzer()
        analyzer.record_query(
            user_id="user_001",
            query="什么是机器学习？",
            intent="knowledge_qa",
            kb_id="kb_001",
            result_count=5,
            duration_ms=2000,
        )

    def test_get_hot_queries(self):
        """应返回热门查询"""
        from app.core.user_behavior_analyzer import UserBehaviorAnalyzer

        analyzer = UserBehaviorAnalyzer()
        analyzer.record_query(
            user_id="user_001", query="什么是机器学习？",
            intent="knowledge_qa", kb_id="kb_001",
            result_count=5, duration_ms=2000,
        )
        analyzer.record_query(
            user_id="user_002", query="什么是机器学习？",
            intent="knowledge_qa", kb_id="kb_001",
            result_count=3, duration_ms=1500,
        )

        hot_queries = analyzer.get_hot_queries(days=7, top_n=10)
        assert len(hot_queries) >= 1
        assert hot_queries[0]["query"] == "什么是机器学习？"

    def test_get_zero_result_queries(self):
        """应返回零结果查询"""
        from app.core.user_behavior_analyzer import UserBehaviorAnalyzer

        analyzer = UserBehaviorAnalyzer()
        analyzer.record_query(
            user_id="user_001", query="量子纠缠的数学证明",
            intent="knowledge_qa", kb_id="kb_001",
            result_count=0, duration_ms=500,
        )

        zero_queries = analyzer.get_zero_result_queries(days=7)
        assert len(zero_queries) >= 1
        assert zero_queries[0]["result_count"] == 0

    def test_get_query_patterns(self):
        """应返回查询模式分析"""
        from app.core.user_behavior_analyzer import UserBehaviorAnalyzer

        analyzer = UserBehaviorAnalyzer()
        for i in range(10):
            analyzer.record_query(
                user_id=f"user_{i:03d}",
                query=f"查询{i}",
                intent="knowledge_qa",
                kb_id="kb_001",
                result_count=5,
                duration_ms=1000 + i * 100,
            )

        patterns = analyzer.get_query_patterns(days=30)
        assert "total_queries" in patterns
        assert "intent_distribution" in patterns

    def test_get_kb_usage_heatmap(self):
        """应返回知识库使用热力图数据"""
        from app.core.user_behavior_analyzer import UserBehaviorAnalyzer

        analyzer = UserBehaviorAnalyzer()
        analyzer.record_query(
            user_id="user_001", query="测试",
            intent="knowledge_qa", kb_id="kb_001",
            result_count=3, duration_ms=1000,
        )

        heatmap = analyzer.get_kb_usage_heatmap(days=30)
        assert isinstance(heatmap, list)
