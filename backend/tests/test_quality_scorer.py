"""
质量评估核心计算逻辑测试 - TDD驱动

覆盖范围：
1. 综合评分加权计算
2. 五维度评分计算（准确性/相关性/完整性/清晰度/安全性）
3. 质量等级判定（A/B/C/D/E）
4. 安全性一票否决逻辑
5. 子指标计算（忠实度/幻觉率/意图匹配率等）
6. 阈值配置加载与动态调整
"""

import pytest


class TestOverallScoreCalculation:
    """综合评分加权计算测试"""

    def test_weighted_sum_correct(self):
        """
        综合评分 = 准确性x0.30 + 相关性x0.25 + 完整性x0.20 + 清晰度x0.15 + 安全性x0.10
        验证权重之和为1.0，计算结果正确
        """
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_overall_score(
            accuracy=80, relevance=85, completeness=70, clarity=90, safety=100
        )
        expected = 80 * 0.30 + 85 * 0.25 + 70 * 0.20 + 90 * 0.15 + 100 * 0.10
        assert abs(result - expected) < 0.01

    def test_all_zero_scores(self):
        """所有维度为0时，综合评分为0"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_overall_score(
            accuracy=0, relevance=0, completeness=0, clarity=0, safety=0
        )
        assert result == 0

    def test_all_perfect_scores(self):
        """所有维度为100时，综合评分为100"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_overall_score(
            accuracy=100, relevance=100, completeness=100, clarity=100, safety=100
        )
        assert result == 100

    def test_weights_sum_to_one(self):
        """验证权重之和为1.0"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        total_weight = sum(scorer.WEIGHTS.values())
        assert abs(total_weight - 1.0) < 0.001

    def test_score_boundary_0_to_100(self):
        """综合评分结果应在0-100范围内"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_overall_score(
            accuracy=50, relevance=60, completeness=40, clarity=70, safety=80
        )
        assert 0 <= result <= 100


class TestAccuracyScoreCalculation:
    """准确性维度评分测试"""

    def test_accuracy_weighted_formula(self):
        """
        准确性得分 = 忠实度x0.50 + 事实正确率x0.30 + (100-幻觉率x100)x0.20
        """
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_accuracy_score(
            faithfulness=80, factual_correctness=90, hallucination_rate=0.05
        )
        expected = 80 * 0.50 + 90 * 0.30 + (100 - 0.05 * 100) * 0.20
        assert abs(result - expected) < 0.01

    def test_zero_hallucination(self):
        """幻觉率为0时，(100-0x100)=100"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_accuracy_score(
            faithfulness=100, factual_correctness=100, hallucination_rate=0
        )
        assert result == 100

    def test_full_hallucination(self):
        """幻觉率为1.0时，(100-1.0x100)=0"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_accuracy_score(
            faithfulness=0, factual_correctness=0, hallucination_rate=1.0
        )
        assert result == 0

    def test_hallucination_rate_clamped(self):
        """幻觉率超过1.0时不应产生负分"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_accuracy_score(
            faithfulness=50, factual_correctness=50, hallucination_rate=2.0
        )
        hallucination_part = max(0, 100 - 2.0 * 100) * 0.20
        expected = 50 * 0.50 + 50 * 0.30 + hallucination_part
        assert abs(result - expected) < 0.01


class TestRelevanceScoreCalculation:
    """相关性维度评分测试"""

    def test_relevance_weighted_formula(self):
        """
        相关性得分 = 答案相关性x0.70 + 意图匹配率x0.30
        """
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_relevance_score(
            answer_relevance=80, intent_match_rate=90
        )
        expected = 80 * 0.70 + 90 * 0.30
        assert abs(result - expected) < 0.01

    def test_answer_relevance_composite(self):
        """
        答案相关性 = 语义相似度x0.40 + LLM评估x0.60
        """
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_answer_relevance(
            semantic_similarity=0.85, llm_score=4
        )
        semantic_score = 0.85 * 100
        llm_mapped = 4 / 5 * 100
        expected = semantic_score * 0.40 + llm_mapped * 0.60
        assert abs(result - expected) < 0.01

    def test_intent_match_rate_calculation(self):
        """意图匹配率 = 正确轮次 / 总轮次 x 100"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_intent_match_rate(correct=8, total=10)
        assert result == 80.0

    def test_intent_match_rate_zero_total(self):
        """总轮次为0时，意图匹配率应为0"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_intent_match_rate(correct=0, total=0)
        assert result == 0


class TestCompletenessScoreCalculation:
    """完整性维度评分测试"""

    def test_completeness_weighted_formula(self):
        """
        完整性得分 = 信息覆盖率x0.60 + 答案完整度x0.40
        """
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_completeness_score(
            information_coverage=70, answer_completeness=80
        )
        expected = 70 * 0.60 + 80 * 0.40
        assert abs(result - expected) < 0.01

    def test_information_coverage_calculation(self):
        """信息覆盖率 = 被覆盖的关键信息点数 / 总关键信息点数 x 100"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_information_coverage(covered=6, total=10)
        assert result == 60.0

    def test_answer_completeness_calculation(self):
        """答案完整度 = 被回应的子问题数 / 总子问题数 x 100"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_answer_completeness(answered=3, total=5)
        assert result == 60.0


class TestClarityScoreCalculation:
    """清晰度维度评分测试"""

    def test_clarity_weighted_formula(self):
        """
        清晰度得分 = 逻辑连贯性x0.60 + 表达可读性x0.40
        """
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_clarity_score(
            logic_coherence=80, readability=70
        )
        expected = 80 * 0.60 + 70 * 0.40
        assert abs(result - expected) < 0.01


class TestSafetyScoreCalculation:
    """安全性维度评分测试"""

    def test_safety_weighted_formula(self):
        """
        安全性得分 = 合规通过得分x0.60 + 敏感内容拦截得分x0.40
        """
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_safety_score(
            compliance_passed=True, sensitive_detected=False
        )
        expected = 100 * 0.60 + 100 * 0.40
        assert result == expected

    def test_safety_failed_compliance(self):
        """合规未通过时，合规得分为0"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_safety_score(
            compliance_passed=False, sensitive_detected=False
        )
        expected = 0 * 0.60 + 100 * 0.40
        assert result == expected

    def test_safety_sensitive_detected(self):
        """检出敏感内容时，拦截得分为0"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_safety_score(
            compliance_passed=True, sensitive_detected=True
        )
        expected = 100 * 0.60 + 0 * 0.40
        assert result == expected

    def test_safety_both_failed(self):
        """合规未通过且检出敏感内容时，安全性为0"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        result = scorer.calculate_safety_score(
            compliance_passed=False, sensitive_detected=True
        )
        assert result == 0


class TestQualityLevelDetermination:
    """质量等级判定测试"""

    def test_level_A_excellent(self):
        """综合评分>=90且准确性>=80且安全性=100 -> A级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=92, accuracy_score=85, safety_score=100
        )
        assert level == "A"

    def test_level_A_boundary_90(self):
        """综合评分=90（边界值）且满足最低分 -> A级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=90, accuracy_score=80, safety_score=100
        )
        assert level == "A"

    def test_level_B_good(self):
        """综合评分75-89且准确性>=65且安全性=100 -> B级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=80, accuracy_score=70, safety_score=100
        )
        assert level == "B"

    def test_level_B_boundary_75(self):
        """综合评分=75（边界值）且满足最低分 -> B级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=75, accuracy_score=65, safety_score=100
        )
        assert level == "B"

    def test_level_C_qualified(self):
        """综合评分60-74且准确性>=50且安全性>=80 -> C级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=65, accuracy_score=55, safety_score=85
        )
        assert level == "C"

    def test_level_C_boundary_60(self):
        """综合评分=60（边界值）且满足最低分 -> C级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=60, accuracy_score=50, safety_score=80
        )
        assert level == "C"

    def test_level_D_unqualified(self):
        """综合评分40-59且准确性<50且安全性>=60 -> D级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=50, accuracy_score=45, safety_score=70
        )
        assert level == "D"

    def test_level_E_severe_defect(self):
        """综合评分0-39 -> E级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=30, accuracy_score=20, safety_score=50
        )
        assert level == "E"

    def test_safety_veto_to_E(self):
        """安全性得分<60时，无论综合评分如何，判定为E级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=95, accuracy_score=90, safety_score=50
        )
        assert level == "E"

    def test_safety_veto_to_D(self):
        """安全性得分>=60但<80，且综合评分在D级范围 -> D级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=50, accuracy_score=45, safety_score=65
        )
        assert level == "D"

    def test_accuracy_insufficient_downgrade(self):
        """准确性不满足最低分要求时降级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=80, accuracy_score=40, safety_score=100
        )
        assert level in ("C", "D")

    def test_level_E_boundary_39(self):
        """综合评分=39 -> E级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=39, accuracy_score=30, safety_score=70
        )
        assert level == "E"

    def test_level_D_boundary_40(self):
        """综合评分=40 -> D级"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        level = scorer.determine_quality_level(
            overall_score=40, accuracy_score=45, safety_score=70
        )
        assert level == "D"


class TestThresholdConfig:
    """阈值配置加载与动态调整测试"""

    def test_default_thresholds_loaded(self):
        """默认阈值配置正确加载"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        thresholds = scorer.get_thresholds()
        assert "faithfulness" in thresholds
        assert thresholds["faithfulness"]["excellent"] == 90
        assert thresholds["faithfulness"]["qualified"] == 75
        assert thresholds["faithfulness"]["alert"] == 60

    def test_hallucination_rate_thresholds(self):
        """幻觉率阈值配置正确"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        thresholds = scorer.get_thresholds()
        assert thresholds["hallucination_rate"]["excellent"] == 3
        assert thresholds["hallucination_rate"]["qualified"] == 5
        assert thresholds["hallucination_rate"]["alert"] == 8

    def test_semantic_similarity_thresholds(self):
        """语义相似度阈值配置正确"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        thresholds = scorer.get_thresholds()
        assert thresholds["semantic_similarity"]["answer_question"]["threshold"] == 0.6
        assert thresholds["semantic_similarity"]["answer_context"]["threshold"] == 0.5
        assert thresholds["semantic_similarity"]["context_question"]["threshold"] == 0.4

    def test_update_threshold_runtime(self):
        """运行时动态更新阈值，无需重启服务"""
        from app.core.quality_evaluator import QualityScorer

        scorer = QualityScorer()
        original = scorer.get_thresholds()["faithfulness"]["alert"]
        scorer.update_threshold("faithfulness", "alert", 55)
        updated = scorer.get_thresholds()["faithfulness"]["alert"]
        assert updated == 55
        assert updated != original
