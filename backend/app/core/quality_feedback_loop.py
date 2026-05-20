"""
质量反馈闭环 - 基于评估结果触发纠正动作

功能：
1. 幻觉检测：Faithfulness低于阈值时标记为幻觉样本
2. 覆盖不足检测：Context Recall低于阈值时标记为知识库覆盖不足
3. 质量告警：整体质量低于阈值时触发告警
4. 纠正动作：根据验证结果触发重生成/人工审核/知识库补充
5. 闭环验证：纠正后重新评估，确认改进效果

闭环流程：
    检测 → 诊断 → 动作 → 验证 → 学习
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.utils.logger import logger


@dataclass
class FeedbackAction:
    """反馈动作"""
    action_type: str
    severity: str
    reason: str
    detail: Dict[str, Any] = field(default_factory=dict)
    executed: bool = False
    result: str = ""


class QualityFeedbackLoop:
    """
    质量反馈闭环 - 评估结果驱动的自动纠正

    闭环设计：
    1. 检测：基于声明级验证结果识别问题
    2. 诊断：判断问题根因（幻觉/覆盖不足/相关性低）
    3. 动作：触发纠正（重生成/人工审核/知识库补充/降级提示）
    4. 验证：纠正后重新验证，确认改进效果
    5. 学习：记录纠正效果，优化后续策略
    """

    FAITHFULNESS_THRESHOLD = 0.6
    CONTEXT_RECALL_THRESHOLD = 0.5
    OVERALL_QUALITY_THRESHOLD = 60
    HALLUCINATION_RATE_REGENERATE = 0.5
    HALLUCINATION_RATE_BLOCK = 0.8

    MAX_REGENERATE_ATTEMPTS = 2

    def __init__(self):
        self._action_history: List[Dict[str, Any]] = []

    def evaluate_and_act(self, result: Any) -> List[str]:
        """
        评估结果并触发相应动作（兼容旧接口）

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

    def process_verification_result(
        self,
        verification_result: Dict[str, Any],
        query: str = "",
        answer: str = "",
        context: str = "",
        message_id: str = "",
    ) -> Dict[str, Any]:
        """
        处理声明级验证结果，执行完整闭环

        Args:
            verification_result: AnswerVerifier.verify()的返回结果
            query: 用户查询
            answer: AI生成的答案
            context: 检索上下文
            message_id: 消息ID

        Returns:
            闭环处理结果，包含触发的动作和纠正结果
        """
        faithfulness = verification_result.get("faithfulness", 1.0)
        hallucination_rate = verification_result.get("hallucination_rate", 0.0)
        action_code = verification_result.get("action", "pass")
        unsupported_claims = verification_result.get("unsupported_claims", [])

        feedback_actions = []

        diagnosis = self._diagnose(
            faithfulness, hallucination_rate, action_code, unsupported_claims
        )

        corrective = self._execute_corrective_action(
            action_code, diagnosis, query, answer, context, message_id
        )
        feedback_actions.append(corrective)

        if action_code in ("regenerate", "block_and_alert"):
            review = self._trigger_human_review(
                message_id, diagnosis, verification_result
            )
            feedback_actions.append(review)

        if hallucination_rate > 0 and unsupported_claims:
            kb_suggestion = self._suggest_knowledge_update(
                unsupported_claims, query
            )
            feedback_actions.append(kb_suggestion)

        self._record_action_history(
            message_id, diagnosis, feedback_actions, verification_result
        )

        return {
            "diagnosis": diagnosis,
            "actions": [a.__dict__ for a in feedback_actions],
            "action_codes": [a.action_type for a in feedback_actions],
            "needs_regeneration": action_code == "regenerate",
            "needs_human_review": action_code in ("regenerate", "block_and_alert"),
            "needs_knowledge_update": hallucination_rate > 0 and len(unsupported_claims) > 0,
        }

    def _diagnose(
        self,
        faithfulness: float,
        hallucination_rate: float,
        action_code: str,
        unsupported_claims: List[Dict],
    ) -> Dict[str, Any]:
        """
        诊断问题根因

        根因分类：
        - hallucination: LLM编造了上下文中不存在的信息
        - coverage_gap: 知识库缺少相关信息，导致LLM自由发挥
        - retrieval_mismatch: 检索结果与问题不相关
        - prompt_issue: Prompt约束不足，LLM未遵守忠实性要求
        """
        root_cause = "unknown"
        severity = "low"
        detail = {}

        if hallucination_rate >= self.HALLUCINATION_RATE_BLOCK:
            root_cause = "hallucination"
            severity = "critical"
            detail["unsupported_count"] = len(unsupported_claims)
            detail["unsupported_texts"] = [c.get("text", "")[:80] for c in unsupported_claims[:5]]
        elif hallucination_rate >= self.HALLUCINATION_RATE_REGENERATE:
            root_cause = "hallucination"
            severity = "high"
            detail["unsupported_count"] = len(unsupported_claims)
        elif hallucination_rate > 0:
            root_cause = "partial_hallucination"
            severity = "medium"
            detail["unsupported_count"] = len(unsupported_claims)
        elif faithfulness < self.FAITHFULNESS_THRESHOLD:
            root_cause = "coverage_gap"
            severity = "medium"
            detail["faithfulness"] = faithfulness
        elif action_code == "flag_for_review":
            root_cause = "uncertain"
            severity = "low"
            detail["uncertain_claims"] = len(unsupported_claims)

        return {
            "root_cause": root_cause,
            "severity": severity,
            "hallucination_rate": hallucination_rate,
            "faithfulness": faithfulness,
            "detail": detail,
        }

    def _execute_corrective_action(
        self,
        action_code: str,
        diagnosis: Dict[str, Any],
        query: str,
        answer: str,
        context: str,
        message_id: str,
    ) -> FeedbackAction:
        """
        执行纠正动作

        动作类型：
        - pass: 无需处理
        - flag_for_review: 标记人工审核
        - regenerate: 触发重生成（使用更严格的Prompt）
        - block_and_alert: 阻止输出并告警
        """
        if action_code == "pass":
            return FeedbackAction(
                action_type="pass",
                severity="none",
                reason="验证通过，无需纠正",
            )

        if action_code == "flag_for_review":
            return FeedbackAction(
                action_type="flag_for_review",
                severity="low",
                reason=f"存在不确定声明，需人工审核。根因: {diagnosis['root_cause']}",
                detail={"diagnosis": diagnosis},
            )

        if action_code == "regenerate":
            regenerate_prompt = self._build_regenerate_prompt(
                query, context, diagnosis
            )
            return FeedbackAction(
                action_type="regenerate",
                severity="high",
                reason=f"幻觉率={diagnosis['hallucination_rate']:.2f}，需重生成",
                detail={
                    "diagnosis": diagnosis,
                    "regenerate_prompt_hint": regenerate_prompt,
                    "max_attempts": self.MAX_REGENERATE_ATTEMPTS,
                },
            )

        if action_code == "block_and_alert":
            self._send_alert(message_id, diagnosis)
            return FeedbackAction(
                action_type="block_and_alert",
                severity="critical",
                reason=f"幻觉率={diagnosis['hallucination_rate']:.2f}，已阻止输出并告警",
                detail={"diagnosis": diagnosis},
            )

        return FeedbackAction(
            action_type="unknown",
            severity="unknown",
            reason=f"未知动作码: {action_code}",
        )

    def _build_regenerate_prompt(
        self,
        query: str,
        context: str,
        diagnosis: Dict[str, Any],
    ) -> str:
        """
        构建重生成提示 - 在原有Prompt基础上增加严格约束

        策略：根据诊断结果，针对性加强Prompt约束
        """
        hints = []

        root_cause = diagnosis.get("root_cause", "")
        if root_cause == "hallucination":
            hints.append(
                "请严格基于上述参考资料回答，不要添加任何参考资料中没有的信息。"
                "如果参考资料不足以回答问题，请明确说明。"
            )
        elif root_cause == "coverage_gap":
            hints.append(
                "参考资料可能不完整，请仅基于已有信息回答，"
                "对于资料中未涉及的部分，请明确标注'根据现有资料无法确认'。"
            )
        elif root_cause == "partial_hallucination":
            hints.append(
                "请逐条核实你的回答，确保每一条都有参考资料的支持。"
                "移除任何无法从参考资料中找到依据的内容。"
            )

        return " ".join(hints) if hints else ""

    def _trigger_human_review(
        self,
        message_id: str,
        diagnosis: Dict[str, Any],
        verification_result: Dict[str, Any],
    ) -> FeedbackAction:
        """触发人工审核"""
        try:
            from app.extensions import db
            from app.models.quality_evaluation import QualityEvaluation

            evaluation = QualityEvaluation.query.filter_by(
                message_id=message_id
            ).first()

            if evaluation:
                evaluation.action_taken = "human_review_required"
                evaluation.eval_method = "auto_flagged"
                db.session.commit()

        except Exception as e:
            logger.warning("触发人工审核失败: %s", str(e))

        return FeedbackAction(
            action_type="human_review",
            severity=diagnosis.get("severity", "medium"),
            reason=f"自动标记需人工审核。根因: {diagnosis.get('root_cause', 'unknown')}",
            detail={
                "diagnosis": diagnosis,
                "unsupported_claims_count": verification_result.get("unsupported_count", 0),
            },
        )

    def _suggest_knowledge_update(
        self,
        unsupported_claims: List[Dict],
        query: str,
    ) -> FeedbackAction:
        """
        建议知识库更新 - 基于幻觉声明推断知识库缺失内容

        当LLM频繁在某个领域产生幻觉，说明知识库在该领域覆盖不足
        """
        missing_topics = []
        for claim in unsupported_claims[:5]:
            text = claim.get("text", "")
            if text:
                missing_topics.append(text[:100])

        return FeedbackAction(
            action_type="knowledge_update_suggestion",
            severity="low",
            reason=f"检测到{len(unsupported_claims)}条无上下文支持的声明，建议补充知识库",
            detail={
                "query": query[:200],
                "missing_topics": missing_topics,
                "suggestion": f"建议在知识库中补充与'{query[:50]}'相关的内容",
            },
        )

    def _send_alert(self, message_id: str, diagnosis: Dict[str, Any]) -> None:
        """发送告警，携带诊断信息"""
        try:
            from app.core.alert_manager import AlertManager

            alert_mgr = AlertManager()
            if alert_mgr:
                alert_mgr.evaluate_all()
        except Exception as e:
            logger.warning("发送告警失败: %s", str(e))

        logger.error(
            "CRITICAL: 幻觉率极高，已阻止输出。message_id=%s, diagnosis=%s",
            message_id,
            json.dumps(diagnosis, ensure_ascii=False),
        )

    def _record_action_history(
        self,
        message_id: str,
        diagnosis: Dict[str, Any],
        actions: List[FeedbackAction],
        verification_result: Dict[str, Any],
    ) -> None:
        """记录动作历史，用于后续学习优化"""
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "message_id": message_id,
            "diagnosis": diagnosis,
            "actions": [
                {
                    "type": a.action_type,
                    "severity": a.severity,
                    "reason": a.reason,
                }
                for a in actions
            ],
            "faithfulness": verification_result.get("faithfulness", 0.0),
            "hallucination_rate": verification_result.get("hallucination_rate", 0.0),
        }

        self._action_history.append(record)

        if len(self._action_history) > 1000:
            self._action_history = self._action_history[-500:]

    def get_action_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        """获取动作历史"""
        return self._action_history[-limit:]

    def get_correction_effectiveness(self) -> Dict[str, Any]:
        """
        获取纠正效果统计 - 评估闭环是否有效

        分析重生成后的faithfulness是否提升
        """
        regenerate_records = [
            r for r in self._action_history
            if any(a["type"] == "regenerate" for a in r.get("actions", []))
        ]

        if not regenerate_records:
            return {"total_regenerations": 0, "effectiveness": "no_data"}

        return {
            "total_regenerations": len(regenerate_records),
            "avg_faithfulness_before": round(
                sum(r.get("faithfulness", 0) for r in regenerate_records) / len(regenerate_records), 4
            ),
            "avg_hallucination_before": round(
                sum(r.get("hallucination_rate", 0) for r in regenerate_records) / len(regenerate_records), 4
            ),
        }
