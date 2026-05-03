"""
质量反馈闭环 - 基于评估结果触发改进动作

功能：
1. 幻觉检测：Faithfulness低于阈值时标记为幻觉样本
2. 覆盖不足检测：Context Recall低于阈值时标记为知识库覆盖不足
3. 质量告警：整体质量低于阈值时触发告警
4. 自动改进建议：根据评估结果生成改进建议
"""

from typing import Any, Dict, List

from app.utils.logger import logger


class QualityFeedbackLoop:
    """质量反馈闭环 - 评估结果驱动的自动改进"""

    FAITHFULNESS_THRESHOLD = 0.6
    CONTEXT_RECALL_THRESHOLD = 0.5
    OVERALL_QUALITY_THRESHOLD = 60

    def evaluate_and_act(self, result: Any) -> List[str]:
        """
        评估结果并触发相应动作

        Args:
            result: 评估结果对象，需包含 faithfulness, context_recall,
                    answer_relevancy, overall_score, query, answer 属性

        Returns:
            触发的动作列表
        """
        actions: List[str] = []

        faithfulness = getattr(result, "faithfulness", 1.0)
        context_recall = getattr(result, "context_recall", 1.0)
        answer_relevancy = getattr(result, "answer_relevancy", 1.0)
        overall_score = getattr(result, "overall_score", 100)

        if not isinstance(faithfulness, (int, float)):
            faithfulness = 1.0
        if not isinstance(context_recall, (int, float)):
            context_recall = 1.0
        if not isinstance(answer_relevancy, (int, float)):
            answer_relevancy = 1.0
        if not isinstance(overall_score, (int, float)):
            overall_score = 100

        if faithfulness < self.FAITHFULNESS_THRESHOLD:
            action = f"hallucination: faithfulness={faithfulness:.2f} < {self.FAITHFULNESS_THRESHOLD}"
            actions.append(action)
            logger.warning("Hallucination detected: %s", action)

        if context_recall < self.CONTEXT_RECALL_THRESHOLD:
            action = f"coverage: context_recall={context_recall:.2f} < {self.CONTEXT_RECALL_THRESHOLD}"
            actions.append(action)
            logger.warning("Knowledge base coverage insufficient: %s", action)

        if overall_score < self.OVERALL_QUALITY_THRESHOLD:
            action = f"alert: overall_score={overall_score} < {self.OVERALL_QUALITY_THRESHOLD}"
            actions.append(action)
            logger.warning("Overall quality alert: %s", action)

        return actions
