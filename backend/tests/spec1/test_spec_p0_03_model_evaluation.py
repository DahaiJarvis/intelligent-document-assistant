"""
SPEC-P0-03: 模型评估Pipeline - TDD测试

测试目标:
1. RAGAS评估指标计算
2. 评测数据集加载
3. 评估Pipeline编排
4. 质量闭环机制
5. 评估报告API

TDD阶段: Red
"""

import pytest
from unittest.mock import MagicMock, patch
from typing import Dict, Any, List


# ============================================================
# 1. RAGAS评估指标测试
# ============================================================

class TestRAGASEvaluator:
    """测试RAGAS评估指标计算"""

    @pytest.fixture
    def mock_llm(self):
        client = MagicMock()
        client._mock_mode = False
        client._configured = True
        return client

    def test_context_precision_calculation(self, mock_llm):
        """Context Precision应正确计算"""
        from app.core.ragas_evaluator import RAGASEvaluator

        mock_llm.chat.return_value = {
            "content": '{"relevant": true, "reason": "直接回答了问题"}',
            "total_tokens": 50,
            "error": None,
        }

        evaluator = RAGASEvaluator(llm=mock_llm)
        contexts = [
            {"content": "机器学习是AI的分支", "rank": 1},
            {"content": "深度学习使用神经网络", "rank": 2},
            {"content": "Python是编程语言", "rank": 3},
        ]
        score = evaluator.compute_context_precision(
            query="什么是机器学习？",
            contexts=contexts,
            reference_answer="机器学习是人工智能的一个分支"
        )
        assert 0.0 <= score <= 1.0

    def test_context_recall_calculation(self, mock_llm):
        """Context Recall应正确计算"""
        from app.core.ragas_evaluator import RAGASEvaluator

        mock_llm.chat.return_value = {
            "content": '{"covered_points": ["定义", "应用"], "missing_points": []}',
            "total_tokens": 50,
            "error": None,
        }

        evaluator = RAGASEvaluator(llm=mock_llm)
        score = evaluator.compute_context_recall(
            query="什么是机器学习？",
            contexts=[{"content": "机器学习是AI的分支"}],
            reference_answer="机器学习是人工智能的一个分支，通过数据训练模型"
        )
        assert 0.0 <= score <= 1.0

    def test_answer_relevancy_calculation(self, mock_llm):
        """Answer Relevancy应正确计算"""
        from app.core.ragas_evaluator import RAGASEvaluator

        mock_llm.chat.return_value = {
            "content": '{"relevance_score": 0.9, "reason": "直接回答了问题"}',
            "total_tokens": 50,
            "error": None,
        }

        evaluator = RAGASEvaluator(llm=mock_llm)
        score = evaluator.compute_answer_relevancy(
            query="什么是机器学习？",
            answer="机器学习是人工智能的一个分支，通过算法从数据中学习模式"
        )
        assert 0.0 <= score <= 1.0

    def test_faithfulness_calculation(self, mock_llm):
        """Faithfulness应正确计算"""
        from app.core.ragas_evaluator import RAGASEvaluator

        mock_llm.chat.return_value = {
            "content": '{"claims": [{"claim": "机器学习是AI分支", "supported": true}]}',
            "total_tokens": 60,
            "error": None,
        }

        evaluator = RAGASEvaluator(llm=mock_llm)
        score = evaluator.compute_faithfulness(
            query="什么是机器学习？",
            answer="机器学习是人工智能的一个分支",
            contexts=[{"content": "机器学习是人工智能的一个分支，通过数据训练模型"}]
        )
        assert 0.0 <= score <= 1.0

    def test_faithfulness_detects_hallucination(self, mock_llm):
        """Faithfulness应检测幻觉"""
        from app.core.ragas_evaluator import RAGASEvaluator

        mock_llm.chat.return_value = {
            "content": '{"claims": [{"claim": "机器学习发明于1990年", "supported": false}]}',
            "total_tokens": 60,
            "error": None,
        }

        evaluator = RAGASEvaluator(llm=mock_llm)
        score = evaluator.compute_faithfulness(
            query="机器学习何时发明？",
            answer="机器学习发明于1990年",
            contexts=[{"content": "机器学习的概念最早可追溯到1950年代"}]
        )
        assert score < 0.5

    def test_full_ragas_evaluation(self, mock_llm):
        """完整RAGAS评估应返回四个指标"""
        from app.core.ragas_evaluator import RAGASEvaluator

        mock_llm.chat.return_value = {
            "content": '{"score": 0.85, "reason": "good"}',
            "total_tokens": 50,
            "error": None,
        }

        evaluator = RAGASEvaluator(llm=mock_llm)
        result = evaluator.evaluate(
            query="什么是机器学习？",
            answer="机器学习是AI的分支",
            contexts=[{"content": "机器学习是AI的分支"}],
            reference_answer="机器学习是人工智能的分支"
        )
        assert "context_precision" in result
        assert "context_recall" in result
        assert "answer_relevancy" in result
        assert "faithfulness" in result


# ============================================================
# 2. 评测数据集测试
# ============================================================

class TestEvalDataset:
    """测试评测数据集加载和校验"""

    def test_dataset_loading(self, tmp_path):
        """应正确加载评测数据集"""
        from app.core.evaluation_pipeline import EvalDataset

        dataset_file = tmp_path / "test_eval.json"
        dataset_file.write_text('''{
            "dataset_id": "test_v1",
            "qa_pairs": [
                {
                    "id": "eval_001",
                    "query": "什么是机器学习？",
                    "reference_answer": "机器学习是AI的分支",
                    "relevant_context_ids": ["doc_001_chunk_003"],
                    "knowledge_base_id": "kb_eval",
                    "category": "concept_definition",
                    "difficulty": "easy"
                }
            ]
        }''', encoding="utf-8")

        dataset = EvalDataset.load(str(dataset_file))
        assert dataset.dataset_id == "test_v1"
        assert len(dataset.qa_pairs) == 1
        assert dataset.qa_pairs[0].query == "什么是机器学习？"

    def test_dataset_validation_missing_fields(self, tmp_path):
        """缺少必填字段应抛出验证错误"""
        from app.core.evaluation_pipeline import EvalDataset

        dataset_file = tmp_path / "bad_eval.json"
        dataset_file.write_text('''{
            "dataset_id": "test_v1",
            "qa_pairs": [
                {"id": "eval_001"}
            ]
        }''', encoding="utf-8")

        with pytest.raises(ValueError):
            EvalDataset.load(str(dataset_file))

    def test_dataset_category_distribution(self, tmp_path):
        """应正确统计数据集类别分布"""
        from app.core.evaluation_pipeline import EvalDataset

        dataset_file = tmp_path / "dist_eval.json"
        dataset_file.write_text('''{
            "dataset_id": "test_v1",
            "qa_pairs": [
                {"id": "1", "query": "q1", "reference_answer": "a1", "category": "concept", "difficulty": "easy"},
                {"id": "2", "query": "q2", "reference_answer": "a2", "category": "concept", "difficulty": "medium"},
                {"id": "3", "query": "q3", "reference_answer": "a3", "category": "factual", "difficulty": "hard"}
            ]
        }''', encoding="utf-8")

        dataset = EvalDataset.load(str(dataset_file))
        dist = dataset.category_distribution
        assert dist["concept"] == 2
        assert dist["factual"] == 1


# ============================================================
# 3. 评估Pipeline编排测试
# ============================================================

class TestEvaluationPipeline:
    """测试评估Pipeline编排"""

    def test_pipeline_execution(self):
        """Pipeline应按顺序执行评估"""
        from app.core.evaluation_pipeline import EvaluationPipeline

        mock_llm = MagicMock()
        mock_llm._mock_mode = False
        mock_llm._configured = True

        mock_ragas = MagicMock()
        mock_ragas.evaluate.return_value = {
            "context_precision": 0.85,
            "context_recall": 0.75,
            "answer_relevancy": 0.90,
            "faithfulness": 0.88,
        }

        pipeline = EvaluationPipeline(llm=mock_llm, ragas_evaluator=mock_ragas)
        result = pipeline.run_single(
            query="什么是机器学习？",
            answer="机器学习是AI的分支",
            contexts=[{"content": "机器学习是AI的分支"}],
            reference_answer="机器学习是人工智能的分支"
        )
        assert result["overall_quality"] > 0
        assert "metrics" in result

    def test_pipeline_aggregates_results(self):
        """Pipeline应正确汇总多条评估结果"""
        from app.core.evaluation_pipeline import EvaluationPipeline

        mock_llm = MagicMock()
        mock_ragas = MagicMock()
        mock_ragas.evaluate.return_value = {
            "context_precision": 0.8,
            "context_recall": 0.7,
            "answer_relevancy": 0.85,
            "faithfulness": 0.9,
        }

        pipeline = EvaluationPipeline(llm=mock_llm, ragas_evaluator=mock_ragas)
        results = [
            {"metrics": {"context_precision": 0.8, "context_recall": 0.7,
                         "answer_relevancy": 0.85, "faithfulness": 0.9}},
            {"metrics": {"context_precision": 0.9, "context_recall": 0.8,
                         "answer_relevancy": 0.88, "faithfulness": 0.92}},
        ]
        summary = pipeline.aggregate(results)
        assert "mean" in summary
        assert "p25" in summary
        assert "p75" in summary


# ============================================================
# 4. 质量闭环机制测试
# ============================================================

class TestQualityFeedbackLoop:
    """测试质量评估闭环"""

    def test_low_faithfulness_triggers_hallucination_flag(self):
        """Faithfulness低于阈值应标记为幻觉样本"""
        from app.core.quality_feedback_loop import QualityFeedbackLoop

        loop = QualityFeedbackLoop()
        result = MagicMock()
        result.faithfulness = 0.4
        result.query = "什么是机器学习？"
        result.answer = "机器学习发明于1990年"
        result.context_recall = 0.8
        result.answer_relevancy = 0.9

        actions = loop.evaluate_and_act(result)
        assert any("hallucination" in a for a in actions)

    def test_low_context_recall_triggers_coverage_flag(self):
        """Context Recall低于阈值应标记为知识库覆盖不足"""
        from app.core.quality_feedback_loop import QualityFeedbackLoop

        loop = QualityFeedbackLoop()
        result = MagicMock()
        result.faithfulness = 0.9
        result.query = "什么是量子计算？"
        result.answer = "量子计算利用量子力学原理"
        result.context_recall = 0.3
        result.answer_relevancy = 0.8

        actions = loop.evaluate_and_act(result)
        assert any("coverage" in a for a in actions)

    def test_overall_low_quality_triggers_alert(self):
        """整体质量低于阈值应触发告警"""
        from app.core.quality_feedback_loop import QualityFeedbackLoop

        loop = QualityFeedbackLoop()
        result = MagicMock()
        result.faithfulness = 0.5
        result.query = "test"
        result.answer = "bad answer"
        result.context_recall = 0.4
        result.answer_relevancy = 0.5
        result.overall_score = 45

        actions = loop.evaluate_and_act(result)
        assert any("alert" in a for a in actions)

    def test_high_quality_no_actions(self):
        """高质量回答不应触发任何动作"""
        from app.core.quality_feedback_loop import QualityFeedbackLoop

        loop = QualityFeedbackLoop()
        result = MagicMock()
        result.faithfulness = 0.95
        result.query = "test"
        result.answer = "good answer"
        result.context_recall = 0.9
        result.answer_relevancy = 0.92
        result.overall_score = 90

        actions = loop.evaluate_and_act(result)
        assert len(actions) == 0


# ============================================================
# 5. 评估报告API测试
# ============================================================

class TestEvaluationAPI:
    """测试评估报告API"""

    @pytest.fixture
    def app(self):
        from app import create_app
        app = create_app("testing")
        return app

    def test_run_evaluation_endpoint(self, app):
        """POST /api/v1/evaluation/run 应创建评估任务"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("test_user", "user")
            response = client.post(
                "/api/v1/evaluation/run",
                json={"dataset_id": "test_v1"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 201, 202)

    def test_get_evaluation_result_endpoint(self, app):
        """GET /api/v1/evaluation/{id} 应返回评估结果"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("test_user", "user")
            response = client.get(
                "/api/v1/evaluation/eval_test_001",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 404)
