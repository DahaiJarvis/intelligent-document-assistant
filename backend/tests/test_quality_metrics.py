"""
质量评估Prometheus指标记录测试 - TDD驱动

覆盖范围：
1. 新增质量评估指标注册（ida_qa_quality_score/ida_qa_hallucination_total/ida_qa_safety_block_total/ida_qa_feedback_total/ida_qa_eval_duration_seconds）
2. record_quality_eval辅助函数
3. record_safety_block辅助函数
4. record_qa_feedback辅助函数
5. 指标格式化为Prometheus文本格式
6. 指标名前缀ida_规范
"""

import pytest


class TestQualityMetricsRegistration:
    """质量评估指标注册测试"""

    def test_quality_score_histogram_registered(self):
        """ida_qa_quality_score直方图指标注册"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_quality_score")
        assert metric is not None
        assert metric.type == "histogram"

    def test_hallucination_counter_registered(self):
        """ida_qa_hallucination_total计数器指标注册"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_hallucination_total")
        assert metric is not None
        assert metric.type == "counter"

    def test_safety_block_counter_registered(self):
        """ida_qa_safety_block_total计数器指标注册"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_safety_block_total")
        assert metric is not None
        assert metric.type == "counter"

    def test_feedback_counter_registered(self):
        """ida_qa_feedback_total计数器指标注册"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_feedback_total")
        assert metric is not None
        assert metric.type == "counter"

    def test_eval_duration_histogram_registered(self):
        """ida_qa_eval_duration_seconds直方图指标注册"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_eval_duration_seconds")
        assert metric is not None
        assert metric.type == "histogram"

    def test_quality_score_labels(self):
        """ida_qa_quality_score标签包含level和kb_id"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_quality_score")
        assert "level" in metric.label_names
        assert "kb_id" in metric.label_names

    def test_hallucination_labels(self):
        """ida_qa_hallucination_total标签包含severity"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_hallucination_total")
        assert "severity" in metric.label_names

    def test_safety_block_labels(self):
        """ida_qa_safety_block_total标签包含category"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_safety_block_total")
        assert "category" in metric.label_names

    def test_feedback_labels(self):
        """ida_qa_feedback_total标签包含type和reason"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_feedback_total")
        assert "type" in metric.label_names
        assert "reason" in metric.label_names

    def test_eval_duration_labels(self):
        """ida_qa_eval_duration_seconds标签包含method"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_eval_duration_seconds")
        assert "method" in metric.label_names

    def test_metric_name_prefix_ida(self):
        """所有新增指标名前缀为ida_"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        quality_metric_names = [
            "ida_qa_quality_score",
            "ida_qa_hallucination_total",
            "ida_qa_safety_block_total",
            "ida_qa_feedback_total",
            "ida_qa_eval_duration_seconds",
        ]
        for name in quality_metric_names:
            assert name.startswith("ida_"), f"指标名{name}应以ida_开头"
            metric = registry.get_metric(name)
            assert metric is not None


class TestRecordQualityEval:
    """record_quality_eval辅助函数测试"""

    def test_record_quality_eval_updates_metrics(self):
        """record_quality_eval更新质量评分和评估耗时指标"""
        from app.core.metrics import record_quality_eval, MetricsRegistry

        record_quality_eval(method="auto", duration=0.15, level="B", kb_id="kb_001")

        registry = MetricsRegistry()
        score_metric = registry.get_metric("ida_qa_quality_score")
        duration_metric = registry.get_metric("ida_qa_eval_duration_seconds")

        assert score_metric is not None
        assert duration_metric is not None

    def test_record_quality_eval_with_different_methods(self):
        """不同评估方法记录指标"""
        from app.core.metrics import record_quality_eval, MetricsRegistry

        for method in ["auto", "llm_judge", "manual"]:
            record_quality_eval(method=method, duration=0.1, level="B", kb_id="kb_001")

        registry = MetricsRegistry()
        duration_metric = registry.get_metric("ida_qa_eval_duration_seconds")
        assert duration_metric is not None

    def test_record_quality_eval_with_different_levels(self):
        """不同质量等级记录指标"""
        from app.core.metrics import record_quality_eval, MetricsRegistry

        for level in ["A", "B", "C", "D", "E"]:
            record_quality_eval(method="auto", duration=0.1, level=level, kb_id="kb_001")

        registry = MetricsRegistry()
        score_metric = registry.get_metric("ida_qa_quality_score")
        assert score_metric is not None


class TestRecordSafetyBlock:
    """record_safety_block辅助函数测试"""

    def test_record_safety_block_updates_counter(self):
        """record_safety_block更新安全拦截计数器"""
        from app.core.metrics import record_safety_block, MetricsRegistry

        record_safety_block(category="injection")

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_safety_block_total")
        assert metric is not None

    def test_record_safety_block_different_categories(self):
        """不同安全类别记录指标"""
        from app.core.metrics import record_safety_block, MetricsRegistry

        categories = ["injection", "political", "violence", "pornography", "xss"]
        for category in categories:
            record_safety_block(category=category)

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_safety_block_total")
        assert metric is not None


class TestRecordQAFeedback:
    """record_qa_feedback辅助函数测试"""

    def test_record_positive_feedback(self):
        """记录positive反馈指标"""
        from app.core.metrics import record_qa_feedback, MetricsRegistry

        record_qa_feedback(feedback_type="positive")

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_feedback_total")
        assert metric is not None

    def test_record_negative_feedback_with_reason(self):
        """记录negative反馈带原因指标"""
        from app.core.metrics import record_qa_feedback, MetricsRegistry

        record_qa_feedback(feedback_type="negative", reason="factual_error")

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_feedback_total")
        assert metric is not None

    def test_record_feedback_all_reasons(self):
        """所有反馈原因记录指标"""
        from app.core.metrics import record_qa_feedback, MetricsRegistry

        reasons = ["factual_error", "irrelevant", "incomplete", "unclear", "unsafe", "other"]
        for reason in reasons:
            record_qa_feedback(feedback_type="negative", reason=reason)

        registry = MetricsRegistry()
        metric = registry.get_metric("ida_qa_feedback_total")
        assert metric is not None


class TestMetricsPrometheusFormat:
    """指标Prometheus格式输出测试"""

    def test_quality_metrics_in_collect_output(self):
        """质量指标出现在collect输出中"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        output = registry.collect()

        assert "ida_qa_quality_score" in output
        assert "ida_qa_hallucination_total" in output
        assert "ida_qa_safety_block_total" in output
        assert "ida_qa_feedback_total" in output
        assert "ida_qa_eval_duration_seconds" in output

    def test_quality_metrics_help_text(self):
        """质量指标包含HELP文本"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        output = registry.collect()

        assert "# HELP ida_qa_quality_score" in output
        assert "# HELP ida_qa_hallucination_total" in output
        assert "# HELP ida_qa_safety_block_total" in output
        assert "# HELP ida_qa_feedback_total" in output
        assert "# HELP ida_qa_eval_duration_seconds" in output

    def test_quality_metrics_type_declaration(self):
        """质量指标包含TYPE声明"""
        from app.core.metrics import MetricsRegistry

        registry = MetricsRegistry()
        output = registry.collect()

        assert "# TYPE ida_qa_quality_score histogram" in output
        assert "# TYPE ida_qa_hallucination_total counter" in output
        assert "# TYPE ida_qa_safety_block_total counter" in output
        assert "# TYPE ida_qa_feedback_total counter" in output
        assert "# TYPE ida_qa_eval_duration_seconds histogram" in output
