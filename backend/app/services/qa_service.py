"""
问答服务模块

本模块是智能问答的核心业务层，负责协调各组件完成问答流程。

核心职责：
1. 问答处理：接收用户问题，通过SmartRouter路由到对应处理路径（RAG/Agent/Chitchat）
2. 会话管理：创建、查询、删除对话会话
3. 安全防护：对用户输入进行提示词注入检测和XSS清洗
4. Token统计：记录每次LLM调用的Token消耗
5. 流式输出：支持SSE协议的流式问答

工具注册：
- KnowledgeSearchTool: 知识库检索工具
- CRMTool: CRM系统查询工具
- OAAttendanceTool: OA考勤查询工具
- WebSearchTool: 联网搜索工具
- CalculatorTool: 计算器工具
- DocumentSummaryTool: 文档摘要工具
- DocumentCompareTool: 文档对比工具
- ReportGeneratorTool: 报告生成工具
- PythonInterpreterTool: Python解释器工具
"""

import json
import uuid
import threading
from datetime import datetime, timezone
from typing import Any, Dict, Generator, List, Optional, Union

from flask import current_app
from sqlalchemy import desc

from app.extensions import db
from app.models.chat import ChatSession, ChatMessage, TokenUsage
from app.models.knowledge_base import KnowledgeBase
from app.core.llm_client import LLMClient
from app.core.smart_router import SmartRouter
from app.core.deep_fusion_retriever import DeepFusionRetriever
from app.core.tool_registry import AgentToolRegistry, ToolAdapter, ToolMetadata
from app.core.intent_detector import IntentType
from app.security.prompt_injection import PromptInjectionDetector
from app.security.injection_defense import InjectionDefensePipeline
from app.security.xss_protection import XSSProtector
from app.utils.logger import logger


class QAService:
    """
    问答服务 - 处理智能问答的核心业务逻辑

    职责：
    1. 问答处理：接收用户问题，通过SmartRouter路由到对应处理路径
    2. 会话管理：创建、查询、删除对话会话
    3. 安全防护：对用户输入进行提示词注入检测和XSS清洗
    4. Token统计：记录每次LLM调用的Token消耗
    5. 流式输出：支持SSE协议的流式问答
    """

    def __init__(
        self,
        llm: Optional[LLMClient] = None,
        retriever: Optional[DeepFusionRetriever] = None,
        defense_pipeline: Optional[InjectionDefensePipeline] = None,
        smart_router: Optional[SmartRouter] = None,
    ):
        self._llm = llm or LLMClient.get_instance()
        self._retriever = retriever or DeepFusionRetriever.get_instance()
        self._defense_pipeline = defense_pipeline or InjectionDefensePipeline()
        self._tool_registry = self._init_tool_registry()
        self._smart_router = smart_router or SmartRouter(
            llm=self._llm,
            retriever=self._retriever,
            tool_registry=self._tool_registry,
        )

    def _init_tool_registry(self) -> AgentToolRegistry:
        from app.tools.knowledge_search import KnowledgeSearchTool
        from app.tools.crm_tool import CRMTool, OAAttendanceTool
        from app.tools.web_search import WebSearchTool, CalculatorTool
        from app.tools.document_tools import DocumentSummaryTool, DocumentCompareTool, ReportGeneratorTool
        from app.tools.python_interpreter import PythonInterpreterTool

        registry = AgentToolRegistry()

        tools_config = [
            (KnowledgeSearchTool(self._retriever), ToolMetadata(
                name="knowledge_search",
                description="从知识库中检索与查询相关的文档片段",
                category="rag",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "搜索查询"},
                        "knowledge_base_id": {"type": "string", "description": "知识库ID"},
                        "top_k": {"type": "integer", "description": "返回结果数量"},
                    },
                    "required": ["query", "knowledge_base_id"],
                },
            )),
            (CRMTool(), ToolMetadata(
                name="crm_sales",
                description="查询CRM系统的销售数据、订单信息和客户信息",
                category="enterprise",
                requires_auth=True,
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query_type": {"type": "string", "description": "查询类型: order/customer/sales_summary"},
                        "order_id": {"type": "string", "description": "订单ID"},
                        "customer_name": {"type": "string", "description": "客户名称"},
                    },
                },
            )),
            (OAAttendanceTool(), ToolMetadata(
                name="oa_attendance",
                description="查询OA系统的考勤记录、请假信息和加班数据",
                category="enterprise",
                requires_auth=True,
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query_type": {"type": "string", "description": "查询类型: attendance/leave/overtime"},
                        "employee_name": {"type": "string", "description": "员工姓名"},
                        "date": {"type": "string", "description": "查询日期"},
                    },
                },
            )),
            (WebSearchTool(), ToolMetadata(
                name="web_search",
                description="搜索互联网获取实时信息",
                category="utility",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "搜索关键词"},
                    },
                    "required": ["query"],
                },
            )),
            (CalculatorTool(), ToolMetadata(
                name="calculator",
                description="执行数学计算，支持四则运算和常用数学函数",
                category="utility",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "expression": {"type": "string", "description": "数学表达式"},
                    },
                    "required": ["expression"],
                },
            )),
            (DocumentSummaryTool(), ToolMetadata(
                name="document_summary",
                description="生成文档的智能摘要，支持简要摘要、详细摘要和关键要点提取",
                category="document",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "content": {"type": "string", "description": "文档内容"},
                        "mode": {"type": "string", "description": "摘要模式: brief/detailed/key_points"},
                        "query": {"type": "string", "description": "用户关注点（可选）"},
                    },
                    "required": ["content"],
                },
            )),
            (DocumentCompareTool(), ToolMetadata(
                name="document_compare",
                description="对比两份文档的异同，分析核心观点、数据、方法和结论的差异",
                category="document",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "content_a": {"type": "string", "description": "文档A内容"},
                        "content_b": {"type": "string", "description": "文档B内容"},
                        "focus": {"type": "string", "description": "对比关注点（可选）"},
                    },
                    "required": ["content_a", "content_b"],
                },
            )),
            (ReportGeneratorTool(), ToolMetadata(
                name="report_generator",
                description="基于文档内容生成结构化报告，支持研究报告、分析报告和综述报告",
                category="document",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "topic": {"type": "string", "description": "报告主题"},
                        "content": {"type": "string", "description": "参考内容"},
                        "report_type": {"type": "string", "description": "报告类型: research/analysis/summary"},
                    },
                    "required": ["topic"],
                },
            )),
            (PythonInterpreterTool(), ToolMetadata(
                name="python_interpreter",
                description="安全地执行Python代码片段，用于数据处理和数学计算",
                category="utility",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "code": {"type": "string", "description": "Python代码片段"},
                    },
                    "required": ["code"],
                },
            )),
        ]

        for tool_instance, metadata in tools_config:
            adapter = ToolAdapter(tool_instance, metadata)
            registry.register(adapter)

        return registry

    def _async_evaluate_quality(self, app, message_id: str, query: str, context: str, answer: str, sources: Optional[List[Dict]] = None):
        """
        异步执行质量评估，更新消息的quality_score和quality_level

        在后台线程中执行，不阻塞主请求响应
        需要手动推送Flask应用上下文

        评估流程：
        1. 声明级验证（AnswerVerifier）- 核心准确性评估
        2. 关键词检测 + 安全检测 - 快速拦截
        3. 语义相似度分析 - 补充评估
        4. LLM-as-a-Judge - 精准评估（条件触发）
        5. 质量反馈闭环 - 触发纠正动作
        6. 准确性追踪 - 持久化验证结果
        """
        with app.app_context():
            try:
                from app.core.quality_evaluator import (
                    QualityScorer, KeywordDetector, ContentSafetyChecker,
                    SemanticSimilarityAnalyzer, LLMJudgeEvaluator,
                )
                from app.core.answer_verifier import AnswerVerifier
                from app.core.quality_feedback_loop import QualityFeedbackLoop
                from app.core.accuracy_tracker import AccuracyTracker

                scorer = QualityScorer()
                keyword_detector = KeywordDetector()
                safety_checker = ContentSafetyChecker()
                similarity_analyzer = SemanticSimilarityAnalyzer()
                llm_judge = LLMJudgeEvaluator()
                answer_verifier = AnswerVerifier()
                feedback_loop = QualityFeedbackLoop()
                accuracy_tracker = AccuracyTracker()

                step1 = keyword_detector.detect(answer)
                step2 = safety_checker.check(answer)

                safety_score = scorer.calculate_safety_score(
                    compliance_passed=step2["passed"],
                    sensitive_detected=not step2["passed"],
                )

                if not step2["passed"] and safety_score < 60:
                    overall_score = 0.0
                    quality_level = "E"
                    verification_result = {"faithfulness": 0.0, "hallucination_rate": 0.0, "action": "block_and_alert", "unsupported_claims": []}
                    quality_details = {
                        "safety_score": safety_score,
                        "sensitive_flags": step2.get("flags", []),
                        "reason": "内容安全检测未通过",
                    }
                else:
                    verification_result = answer_verifier.verify(
                        query=query,
                        answer=answer,
                        context=context,
                        max_tier="tier1",
                    )

                    effective_context = context if context and context.strip() else ""
                    sim_aq = similarity_analyzer.calculate_answer_question_similarity(answer, query)
                    sim_ac = similarity_analyzer.calculate_answer_context_similarity(answer, effective_context) if effective_context else 0.0
                    min_sim = min(sim_aq, sim_ac) if effective_context else sim_aq

                    llm_result = None
                    if llm_judge.should_trigger(similarity=min_sim):
                        llm_result = llm_judge.evaluate(query, effective_context, answer)

                    accuracy = self._compute_accuracy(
                        scorer, step1, sim_ac, llm_result, verification_result
                    )
                    relevance = self._compute_relevance(scorer, sim_aq, llm_result)
                    completeness = self._compute_completeness(scorer, answer, step1, verification_result, sim_aq)
                    clarity = self._compute_clarity(scorer, answer, step1, llm_result)

                    overall_score = scorer.calculate_overall_score(
                        accuracy=accuracy,
                        relevance=relevance,
                        completeness=completeness,
                        clarity=clarity,
                        safety=safety_score,
                    )
                    quality_level = scorer.determine_quality_level(
                        overall_score, accuracy, safety_score
                    )
                    quality_details = {
                        "accuracy": round(accuracy, 1),
                        "relevance": round(relevance, 1),
                        "completeness": round(completeness, 1),
                        "clarity": round(clarity, 1),
                        "safety": round(safety_score, 1),
                        "keyword_flags": step1.get("flags", []),
                        "similarity": {
                            "answer_question": round(sim_aq, 3),
                            "answer_context": round(sim_ac, 3),
                        },
                        "verification": {
                            "faithfulness": verification_result.get("faithfulness", 0.0),
                            "hallucination_rate": verification_result.get("hallucination_rate", 0.0),
                            "total_claims": verification_result.get("total_claims", 0),
                            "supported_count": verification_result.get("supported_count", 0),
                            "unsupported_count": verification_result.get("unsupported_count", 0),
                            "action": verification_result.get("action", ""),
                        },
                    }
                    if llm_result and "error" not in llm_result:
                        quality_details["llm_scores"] = {
                            k: v for k, v in llm_result.items() if k != "reason"
                        }
                        if "reason" in llm_result:
                            quality_details["llm_reason"] = llm_result["reason"]

                    feedback_result = feedback_loop.process_verification_result(
                        verification_result=verification_result,
                        query=query,
                        answer=answer,
                        context=context or "",
                        message_id=message_id,
                    )
                    quality_details["feedback"] = {
                        "diagnosis": feedback_result.get("diagnosis", {}),
                        "action_codes": feedback_result.get("action_codes", []),
                        "needs_regeneration": feedback_result.get("needs_regeneration", False),
                        "needs_human_review": feedback_result.get("needs_human_review", False),
                    }

                    if feedback_result.get("needs_regeneration") and effective_context:
                        regenerated = self._attempt_regenerate(
                            query, effective_context, answer, feedback_result
                        )
                        if regenerated:
                            quality_details["regenerated_answer"] = regenerated[:500]
                            quality_details["regeneration_applied"] = True

                    try:
                        session = db.session.get(ChatMessage, message_id)
                        session_id = session.session_id if session else ""
                        kb_id = ""
                        if session_id:
                            chat_session = db.session.get(ChatSession, session_id)
                            if chat_session:
                                kb_id = chat_session.knowledge_base_id or ""
                        accuracy_tracker.record_verification(
                            message_id=message_id,
                            session_id=session_id,
                            query=query,
                            answer=answer,
                            verification_result=verification_result,
                            kb_id=kb_id,
                        )
                    except Exception as track_err:
                        logger.warning("记录准确性追踪失败: %s", str(track_err))

                    try:
                        retrieval_feedback = self._evaluate_and_feedback_retrieval(
                            query, sources, kb_id,
                        )
                        if retrieval_feedback:
                            quality_details["retrieval_feedback"] = retrieval_feedback
                    except Exception as rf_err:
                        logger.warning("检索质量反馈失败: %s", str(rf_err))

                msg = db.session.get(ChatMessage, message_id)
                if msg:
                    msg.quality_score = round(overall_score, 1)
                    msg.quality_level = quality_level
                    msg.quality_details = json.dumps(quality_details, ensure_ascii=False)
                    db.session.commit()
                    logger.info(
                        "Quality evaluation done: message_id=%s, score=%.1f, level=%s, faithfulness=%.3f, hallucination=%.3f",
                        message_id, overall_score, quality_level,
                        verification_result.get("faithfulness", 0.0),
                        verification_result.get("hallucination_rate", 0.0),
                    )
            except Exception as e:
                logger.warning("Async quality evaluation failed for message_id=%s: %s", message_id, str(e), exc_info=True)

    @staticmethod
    def _compute_accuracy(scorer, step1, sim_ac, llm_result, verification_result=None):
        """
        计算准确性维度得分

        基于声明级验证结果计算忠实度和幻觉率，替代纯语义相似度代理指标：
        - 忠实度：声明级验证的faithfulness（被上下文支持的声明占比）
        - 事实正确率：语义相似度（无参考答案时的代理指标）
        - 幻觉率：声明级验证的hallucination_rate
        """
        if verification_result and verification_result.get("total_claims", 0) > 0:
            faithfulness = verification_result.get("faithfulness", 0.0) * 100
            hallucination_rate = verification_result.get("hallucination_rate", 0.0)
        elif verification_result and verification_result.get("action") == "no_context":
            faithfulness = 0.0
            hallucination_rate = 0.5
        else:
            hallucination_rate = 0.0
            if step1.get("hallucination_suspect"):
                hallucination_rate = 0.3
            faithfulness = sim_ac * 100

        factual_correctness = sim_ac * 100

        if llm_result and "accuracy" in llm_result:
            llm_acc = llm_result["accuracy"] / 5 * 100
            faithfulness = faithfulness * 0.4 + llm_acc * 0.6

        return scorer.calculate_accuracy_score(faithfulness, factual_correctness, hallucination_rate)

    @staticmethod
    def _compute_relevance(scorer, sim_aq, llm_result):
        """计算相关性维度得分"""
        answer_relevance = sim_aq * 100
        if llm_result and "relevance" in llm_result:
            llm_rel = llm_result["relevance"]
            answer_relevance = scorer.calculate_answer_relevance(sim_aq, llm_rel)

        intent_match_rate = min(sim_aq * 1.2, 1.0) * 100
        return scorer.calculate_relevance_score(answer_relevance, intent_match_rate)

    @staticmethod
    def _compute_completeness(scorer, answer, step1, verification_result=None, sim_aq=0.0):
        """
        计算完整性维度得分

        综合多维度信号评估完整性：
        - 信息覆盖率：基于声明级验证中supported比例和答案-问题语义相似度
        - 答案完整度：基于文本长度和拒绝回答检测
        """
        text_len = len(answer) if answer else 0

        if verification_result and verification_result.get("total_claims", 0) > 0:
            supported_ratio = verification_result.get("supported_count", 0) / verification_result["total_claims"]
            info_coverage = supported_ratio * 60 + sim_aq * 40
        else:
            info_coverage = sim_aq * 50 + min(text_len / 200, 1.0) * 50

        if text_len < 20:
            answer_completeness = 20.0
        elif text_len < 50:
            answer_completeness = 50.0
        elif text_len < 100:
            answer_completeness = 70.0
        else:
            answer_completeness = 85.0

        if step1.get("refusal_detected"):
            info_coverage *= 0.3
            answer_completeness *= 0.3

        return scorer.calculate_completeness_score(info_coverage, answer_completeness)

    @staticmethod
    def _compute_clarity(scorer, answer, step1, llm_result=None):
        """
        计算清晰度维度得分

        综合多维度信号评估清晰度：
        - 逻辑连贯性：优先使用LLM评估结果，其次基于重复率和文本结构
        - 表达可读性：基于文本长度和重复率
        """
        text_len = len(answer) if answer else 0
        repetition_ratio = step1.get("details", {}).get("repetition_ratio", 0) if step1 else 0

        if llm_result and "clarity" in llm_result:
            logic_coherence = llm_result["clarity"] / 5 * 100
        else:
            logic_coherence = 75.0
            if text_len > 50:
                logic_coherence = 80.0
            if text_len > 200:
                logic_coherence = 85.0
            if repetition_ratio > 0.2:
                logic_coherence *= 0.8

        readability = 75.0
        if text_len > 50:
            readability = 80.0
        if text_len > 200:
            readability = 82.0
        if repetition_ratio > 0.2:
            readability *= 0.7

        return scorer.calculate_clarity_score(logic_coherence, readability)

    @staticmethod
    def _quick_verify(
        query: str,
        answer: str,
        context: str,
    ) -> Dict[str, Any]:
        """
        同步快速验证 - 在返回答案前执行Tier0+Tier1验证（零LLM调用，约50-100ms）

        仅使用关键词检测和Embedding匹配，不调用LLM。
        用于在答案返回给用户之前拦截高幻觉率回答。

        Returns:
            {
                "passed": bool,
                "faithfulness": float,
                "hallucination_rate": float,
                "action": str,
                "unsupported_claims": list,
            }
        """
        if not answer or not answer.strip():
            return {"passed": False, "faithfulness": 0.0, "hallucination_rate": 1.0, "action": "block_and_alert", "unsupported_claims": []}

        if not context or not context.strip():
            logger.warning("Quick verify: no context provided, answer may be hallucinated")
            return {"passed": False, "faithfulness": 0.0, "hallucination_rate": 1.0, "action": "block_and_alert", "unsupported_claims": []}

        try:
            from app.core.answer_verifier import AnswerVerifier

            verifier = AnswerVerifier()
            result = verifier.verify(
                query=query,
                answer=answer,
                context=context,
                max_tier="tier2",
            )

            hallucination_rate = result.get("hallucination_rate", 0.0)
            faithfulness = result.get("faithfulness", 0.0)
            action = result.get("action", "pass")

            passed = action not in ("regenerate", "block_and_alert")

            return {
                "passed": passed,
                "faithfulness": faithfulness,
                "hallucination_rate": hallucination_rate,
                "action": action,
                "unsupported_claims": result.get("unsupported_claims", []),
            }
        except Exception as e:
            logger.warning("同步快速验证异常，保守拦截: %s", str(e))
            return {"passed": False, "faithfulness": 0.0, "hallucination_rate": 0.5, "action": "flag_for_review", "unsupported_claims": []}

    @staticmethod
    def _attempt_regenerate(
        query: str,
        context: str,
        original_answer: str,
        feedback_result: Dict[str, Any],
    ) -> Optional[str]:
        """
        尝试重生成答案 - 当幻觉率过高时使用更严格的Prompt重新生成

        仅在异步评估中执行，重生成结果记录到quality_details中，
        不直接替换用户已看到的原始答案（避免前端已展示的内容突变）。

        Returns:
            重生成后的答案，失败返回None
        """
        try:
            from app.core.llm_client import LLMClient

            llm = LLMClient.get_instance()
            if llm is None:
                return None

            actions = feedback_result.get("actions", [])
            regenerate_hint = ""
            for action in actions:
                if action.get("action_type") == "regenerate":
                    regenerate_hint = action.get("detail", {}).get("regenerate_prompt_hint", "")
                    break

            strict_prompt = (
                f"请严格基于以下参考资料回答问题。如果参考资料中没有相关信息，请明确说明，不要编造。\n\n"
                f"参考资料：\n{context[:2000]}\n\n"
                f"用户问题：{query}\n\n"
            )
            if regenerate_hint:
                strict_prompt += f"特别要求：{regenerate_hint}\n\n"
            strict_prompt += "请给出准确、完整的回答，确保每一条信息都能在参考资料中找到依据。"

            result = llm.chat(
                [{"role": "user", "content": strict_prompt}], temperature=0.3
            )
            regenerated = result.get("content", "").strip()

            if regenerated and len(regenerated) > 20:
                logger.info(
                    "答案重生成成功: query=%s, original_len=%d, regenerated_len=%d",
                    query[:50], len(original_answer), len(regenerated),
                )
                return regenerated

            return None
        except Exception as e:
            logger.warning("答案重生成失败: %s", str(e))
            return None

    @staticmethod
    def _evaluate_and_feedback_retrieval(
        query: str,
        sources: Optional[List[Dict]],
        kb_id: str,
    ) -> Optional[Dict[str, Any]]:
        """
        评估检索质量并反馈到检索策略

        流程：
        1. 使用RetrievalEvaluator评估检索指标（embedding模式，零LLM调用）
        2. 使用RetrievalQualityFeedback分析指标，生成调整建议
        3. 将反馈应用到自适应权重学习器，影响后续检索

        Args:
            query: 用户查询
            sources: 检索结果来源列表
            kb_id: 知识库ID

        Returns:
            检索质量反馈结果，包含诊断、建议、权重调整等
        """
        if not sources or not query:
            return None

        try:
            from app.core.retrieval_evaluator import RetrievalEvaluator
            from app.core.retrieval_quality_feedback import RetrievalQualityFeedback

            evaluator = RetrievalEvaluator()
            metrics = evaluator.evaluate(
                query=query,
                results=sources,
                top_k=min(len(sources), 5),
                evaluation_mode="embedding",
            )

            feedback = RetrievalQualityFeedback()
            feedback_result = feedback.analyze(
                query=query,
                retrieval_metrics=metrics,
                sources=sources,
            )

            has_issue = any(feedback_result.get("diagnosis", {}).values())
            if has_issue:
                feedback.apply_to_adaptive_learner(feedback_result, kb_id)

            return {
                "metrics": {
                    "redundancy_rate": metrics.get("redundancy_rate", 0.0),
                    "precision": metrics.get("precision@5", metrics.get("precision@3", 0.0)),
                    "recall": metrics.get("recall@5", metrics.get("recall@3", 0.0)),
                    "mrr": metrics.get("mrr", 0.0),
                    "ndcg": metrics.get("ndcg", 0.0),
                },
                "diagnosis": feedback_result.get("diagnosis", {}),
                "suggestions": feedback_result.get("suggestions", []),
                "weight_adjustments": feedback_result.get("weight_adjustments", {}),
                "parameter_adjustments": feedback_result.get("parameter_adjustments", {}),
            }
        except Exception as e:
            logger.warning("检索质量评估与反馈失败: %s", str(e))
            return None

    def _trigger_quality_evaluation(self, message_id: str, query: str, context: str, answer: str, sources: Optional[List[Dict]] = None):
        """触发异步质量评估"""
        app = current_app._get_current_object()
        thread = threading.Thread(
            target=self._async_evaluate_quality,
            args=(app, message_id, query, context, answer, sources),
            daemon=True,
        )
        thread.start()

    def ask(
        self,
        query: str,
        user_id: str,
        knowledge_base_id: Optional[Union[str, List[str]]] = None,
        document_ids: Optional[List[str]] = None,
        session_id: Optional[str] = None,
        has_files: bool = False,
        file_contexts: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """
        处理用户问答

        处理流程：
        1. 安全检测：提示词注入检测 + XSS清洗
        2. 会话管理：获取或创建对话会话
        3. 智能路由：通过SmartRouter选择处理路径
        4. 结果保存：保存用户消息和助手回复
        5. Token统计：记录Token消耗

        Args:
            query: 用户问题
            user_id: 用户ID
            knowledge_base_id: 知识库ID，支持单个字符串或字符串列表
            session_id: 会话ID

        Returns:
            包含response、sources、route_type等信息的字典
        """
        from app.core.tracing import Span

        # 将knowledge_base_id统一为List[str]格式传给SmartRouter
        normalized_kb_id = self._normalize_knowledge_base_id(knowledge_base_id)

        with Span("qa_service.ask", attributes={"user_id": user_id, "has_kb": knowledge_base_id is not None}):
            return self._ask_impl(
                query, user_id, normalized_kb_id, session_id,
                has_files, file_contexts, document_ids,
            )

    def _ask_impl(
        self,
        query: str,
        user_id: str,
        knowledge_base_id: Optional[Union[str, List[str]]] = None,
        session_id: Optional[str] = None,
        has_files: bool = False,
        file_contexts: Optional[List[Dict]] = None,
        document_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """ask的实际实现"""
        injection_detected, injection_reason = PromptInjectionDetector.detect(query)
        if injection_detected:
            logger.warning("Prompt injection blocked: %s", injection_reason)
            query = PromptInjectionDetector.sanitize(query)

        defense_result = self._defense_pipeline.check_input(query)
        if not defense_result["is_safe"]:
            logger.warning("High-risk input blocked: risk_level=%s, semantic_score=%.3f",
                           defense_result["risk_level"], defense_result["semantic_score"])
            return {
                "response": "您的问题包含不安全的内容，请重新表述。",
                "sources": [],
                "route_type": "blocked",
                "session_id": session_id,
                "token_count": 0,
            }
        query = defense_result["sanitized_input"]

        sanitized_query = XSSProtector.sanitize(query)

        if session_id is None:
            session = self.create_session(user_id, knowledge_base_id)
            session_id = session.id
        else:
            session = db.session.get(ChatSession, session_id)
            if session is None:
                session = self.create_session(user_id, knowledge_base_id)
                session_id = session.id

        user_message = ChatMessage(
            session_id=session_id,
            role="user",
            content=sanitized_query,
        )
        db.session.add(user_message)

        self._auto_update_title(session, sanitized_query)

        db.session.commit()

        result = self._smart_router.route(
            query=sanitized_query,
            knowledge_base_id=knowledge_base_id,
            document_ids=document_ids,
            user_id=user_id,
            session_id=session_id,
            has_files=has_files,
            file_contexts=file_contexts,
        )

        response_text = result.get("response", "")
        context_text = result.get("context", "")

        verify_result = self._quick_verify(
            query=sanitized_query,
            answer=response_text,
            context=context_text,
        )

        if not verify_result["passed"]:
            logger.warning(
                "同步快速验证未通过: hallucination_rate=%.2f, action=%s, 尝试重生成",
                verify_result["hallucination_rate"],
                verify_result["action"],
            )
            regenerated = self._attempt_regenerate(
                query=sanitized_query,
                context=context_text,
                original_answer=response_text,
                feedback_result={"actions": [{"action_type": "regenerate", "detail": {"regenerate_prompt_hint": "请严格基于参考资料回答，不要编造信息"}}]},
            )
            if regenerated and len(regenerated) > 20:
                result["response"] = regenerated
                response_text = regenerated
                logger.info("同步验证触发重生成成功，使用重生成答案")
            else:
                if verify_result["action"] == "block_and_alert":
                    fallback_msg = "抱歉，基于当前检索到的参考资料，无法给出准确回答。建议您尝试换一种方式提问，或确认知识库中是否包含相关文档。"
                    result["response"] = fallback_msg
                    response_text = fallback_msg
                    logger.warning("重生成失败且幻觉率极高，使用兜底回复替代原始答案")

        sources_json = json.dumps(result.get("sources", []), ensure_ascii=False)
        retrieval_source_types = list(set(
            s.get("source", "unknown") for s in result.get("sources", []) if isinstance(s, dict)
        ))
        retrieval_sources_json = json.dumps(retrieval_source_types, ensure_ascii=False)
        assistant_message = ChatMessage(
            session_id=session_id,
            role="assistant",
            content=result.get("response", ""),
            sources=sources_json,
            token_count=result.get("token_count", 0),
            route_type=result.get("route_type", "rag"),
            retrieval_sources=retrieval_sources_json,
        )
        db.session.add(assistant_message)

        if result.get("token_count", 0) > 0:
            completion_tokens = result.get("token_count", 0)
            # 基于completion_tokens估算prompt_tokens
            # RAG场景中prompt包含检索上下文，通常约为completion的2-3倍
            estimated_prompt_tokens = int(completion_tokens * 2.5)
            token_usage = TokenUsage(
                user_id=user_id,
                session_id=session_id,
                model_name=current_app.config.get("DASHSCOPE_MODEL_NAME", "qwen-plus"),
                prompt_tokens=estimated_prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=estimated_prompt_tokens + completion_tokens,
                request_type=result.get("route_type", "qa"),
            )
            db.session.add(token_usage)

        db.session.commit()

        self._trigger_quality_evaluation(
            message_id=assistant_message.id,
            query=sanitized_query,
            context=context_text,
            answer=response_text,
            sources=result.get("sources", []),
        )

        filtered_response, filter_stats = self._defense_pipeline.filter_output(response_text)
        if any(filter_stats.values()):
            logger.info("Output filtered: %s", filter_stats)

        return {
            "response": filtered_response,
            "sources": result.get("sources", []),
            "route_type": result.get("route_type", "rag"),
            "session_id": session_id,
            "message_id": assistant_message.id,
            "token_count": result.get("token_count", 0),
            "trace_id": result.get("trace_id", ""),
        }

    def ask_stream(
        self,
        query: str,
        user_id: str,
        knowledge_base_id: Optional[Union[str, List[str]]] = None,
        document_ids: Optional[List[str]] = None,
        session_id: Optional[str] = None,
        has_files: bool = False,
        file_contexts: Optional[List[Dict]] = None,
    ) -> Generator[Dict[str, Any], None, None]:
        injection_detected, injection_reason = PromptInjectionDetector.detect(query)
        if injection_detected:
            query = PromptInjectionDetector.sanitize(query)

        defense_result = self._defense_pipeline.check_input(query)
        if not defense_result["is_safe"]:
            logger.warning("High-risk input blocked in stream: risk_level=%s", defense_result["risk_level"])
            yield {"type": "content", "data": {"text": "您的问题包含不安全的内容，请重新表述。"}}
            yield {"type": "done", "data": {"route_type": "blocked"}}
            return
        query = defense_result["sanitized_input"]

        sanitized_query = XSSProtector.sanitize(query)

        try:
            if session_id is None:
                session = self.create_session(user_id, knowledge_base_id)
                session_id = session.id
            else:
                session = db.session.get(ChatSession, session_id)
                if session is None:
                    session = self.create_session(user_id, knowledge_base_id)
                    session_id = session.id

            user_message = ChatMessage(
                session_id=session_id,
                role="user",
                content=sanitized_query,
            )
            db.session.add(user_message)

            self._auto_update_title(session, sanitized_query)

            db.session.commit()
        except Exception as e:
            logger.error("Failed to save user message in stream: %s", str(e), exc_info=True)
            yield {"type": "content", "data": {"text": "抱歉，系统处理异常，请稍后重试。"}}
            yield {"type": "done", "data": {"route_type": "error"}}
            return

        full_response = ""
        route_type = "rag"
        sources = []
        stream_context = ""
        stream_error = False
        content_already_streamed = False  # 标记是否已向前端流式推送过content

        yield {"type": "thinking", "data": {"step": "retrieval", "text": "正在检索相关文档..."}}

        try:
            for event in self._smart_router.route_stream(
                query=sanitized_query,
                knowledge_base_id=knowledge_base_id,
                document_ids=document_ids,
                user_id=user_id,
                session_id=session_id,
                has_files=has_files,
                file_contexts=file_contexts,
            ):
                event_type = event.get("type", "")
                event_data = event.get("data", {})

                if event_type == "route":
                    # 从route事件中提前获取意图，用于判断后续content是否需要缓冲
                    intent = event_data.get("intent", "")
                    if intent in ("tool_call",):
                        route_type = "agent"
                    elif intent == "chitchat":
                        route_type = "chitchat"
                    yield event
                elif event_type == "sources":
                    sources = event_data if isinstance(event_data, list) else []
                    source_count = len(sources)
                    logger.info("Stream sources event: type=%s, count=%d", type(event_data).__name__, source_count)
                    if source_count > 0:
                        yield {"type": "thinking", "data": {"step": "retrieval_done", "text": f"检索到{source_count}个相关片段，正在生成答案..."}}
                    else:
                        yield {"type": "thinking", "data": {"step": "retrieval_done", "text": "正在基于已有知识生成答案..."}}
                    yield event
                elif event_type == "content":
                    # RAG路径的content在验证后统一输出，先缓存不推送
                    # Agent和Chitchat路径的content直接推送（无需验证）
                    if route_type == "rag":
                        full_response += event_data.get("text", "")
                    else:
                        text = event_data.get("text", "")
                        full_response += text
                        yield event
                        content_already_streamed = True
                elif event_type == "done":
                    route_type = event_data.get("route_type", route_type)
                    done_sources = event_data.get("sources")
                    if done_sources and isinstance(done_sources, list):
                        if not sources:
                            sources = done_sources
                            source_count = len(sources)
                            yield {"type": "thinking", "data": {"step": "retrieval_done", "text": f"检索到{source_count}个相关片段，正在生成答案..."}}
                    if event_data.get("context"):
                        stream_context = event_data["context"]
                    # Agent/Chitchat路径直接转发done事件
                    if route_type in ("agent", "chitchat") and content_already_streamed:
                        yield event
                elif event_type == "error":
                    stream_error = True
                    yield event
                elif event_type in ("thought", "plan", "act", "observe", "tool_result", "respond"):
                    yield event
        except Exception as e:
            logger.error("Stream generation failed: %s", str(e), exc_info=True)
            if not full_response:
                full_response = "抱歉，生成回答时出现错误，请稍后重试。"
            stream_error = True

        if not full_response and not stream_error:
            full_response = "抱歉，未能生成有效回答，请重新提问。"

        filtered_full_response, filter_stats = self._defense_pipeline.filter_output(full_response)
        if any(filter_stats.values()):
            logger.info("Stream output filtered: %s", filter_stats)

        final_answer = filtered_full_response

        # RAG路径：验证后统一输出content，避免原始答案+重生成答案重复展示
        if route_type == "rag" and stream_context and filtered_full_response:
            yield {"type": "thinking", "data": {"step": "verification", "text": "正在验证答案准确性..."}}

            verify_result = self._quick_verify(
                query=sanitized_query,
                answer=filtered_full_response,
                context=stream_context,
            )

            if not verify_result["passed"]:
                logger.warning(
                    "流式快速验证未通过: hallucination_rate=%.2f, action=%s, 尝试重生成",
                    verify_result["hallucination_rate"],
                    verify_result["action"],
                )
                yield {"type": "thinking", "data": {"step": "regenerating", "text": "答案准确性不足，正在重新生成..."}}

                regenerated = self._attempt_regenerate(
                    query=sanitized_query,
                    context=stream_context,
                    original_answer=filtered_full_response,
                    feedback_result={"actions": [{"action_type": "regenerate", "detail": {"regenerate_prompt_hint": "请严格基于参考资料回答，不要编造信息"}}]},
                )
                if regenerated and len(regenerated) > 20:
                    final_answer = regenerated
                    logger.info("流式验证触发重生成成功，使用重生成答案")
                else:
                    if verify_result["action"] == "block_and_alert":
                        final_answer = "抱歉，基于当前检索到的参考资料，无法给出准确回答。建议您尝试换一种方式提问，或确认知识库中是否包含相关文档。"
                        logger.warning("流式重生成失败且幻觉率极高，使用兜底回复替代原始答案")
            else:
                yield {"type": "thinking", "data": {"step": "verified", "text": "答案验证通过，正在输出..."}}

        # RAG路径：验证后统一流式输出最终答案
        # Agent/Chitchat路径：content已在上方直接推送，此处不重复输出
        if not content_already_streamed:
            chunk_size = 4
            for i in range(0, len(final_answer), chunk_size):
                yield {"type": "content", "data": {"text": final_answer[i:i + chunk_size]}}

        yield {"type": "done", "data": {"route_type": route_type, "sources": sources}}

        try:
            sources_json = json.dumps(sources, ensure_ascii=False)
            retrieval_source_types = list(set(
                s.get("source", "unknown") for s in sources if isinstance(s, dict)
            ))
            retrieval_sources_json = json.dumps(retrieval_source_types, ensure_ascii=False)
            assistant_message = ChatMessage(
                session_id=session_id,
                role="assistant",
                content=final_answer,
                sources=sources_json,
                route_type=route_type,
                retrieval_sources=retrieval_sources_json,
            )
            db.session.add(assistant_message)

            llm_stats = self._llm.get_stats()
            # 基于LLM统计和回答长度综合估算Token消耗
            # 流式输出无法精确统计，使用回答长度/字符Token比估算completion_tokens
            # 中文字符约1.5 token/字，英文字符约0.25 token/字，取中间值0.5
            estimated_completion_tokens = max(len(final_answer) // 2, 1)
            estimated_prompt_tokens = int(estimated_completion_tokens * 2.5)  # Prompt通常约为completion的2-3倍
            estimated_total_tokens = estimated_prompt_tokens + estimated_completion_tokens
            token_usage = TokenUsage(
                user_id=user_id,
                session_id=session_id,
                model_name=current_app.config.get("DASHSCOPE_MODEL_NAME", "qwen-plus"),
                prompt_tokens=estimated_prompt_tokens,
                completion_tokens=estimated_completion_tokens,
                total_tokens=estimated_total_tokens,
                request_type=route_type,
            )
            db.session.add(token_usage)

            db.session.commit()

            self._trigger_quality_evaluation(
                message_id=assistant_message.id,
                query=sanitized_query,
                context=stream_context,
                answer=final_answer,
                sources=sources,
            )

            yield {
                "type": "message_info",
                "data": {
                    "message_id": assistant_message.id,
                    "session_id": session_id,
                },
            }
        except Exception as e:
            logger.error("Failed to save assistant message in stream: %s", str(e), exc_info=True)
            try:
                db.session.rollback()
            except Exception:
                pass

    @staticmethod
    def _normalize_knowledge_base_id(
        knowledge_base_id: Optional[Union[str, List[str]]] = None,
    ) -> Optional[Union[str, List[str]]]:
        """
        将knowledge_base_id统一为List[str]格式（多知识库场景）

        当前端传入数组时，直接使用；当传入单个字符串时，保持原样。
        SmartRouter内部会根据类型判断是否走多库检索分支。

        Args:
            knowledge_base_id: 原始知识库ID，可能是字符串或字符串列表

        Returns:
            统一格式后的knowledge_base_id
        """
        if knowledge_base_id is None:
            return None
        if isinstance(knowledge_base_id, list):
            if len(knowledge_base_id) == 0:
                return None
            if len(knowledge_base_id) == 1:
                return knowledge_base_id[0]
            return knowledge_base_id
        return knowledge_base_id

    def create_session(
        self, user_id: str, knowledge_base_id: Optional[str] = None, title: str = "新对话"
    ) -> ChatSession:
        session = ChatSession(
            user_id=user_id,
            knowledge_base_id=knowledge_base_id,
            title=title,
        )
        db.session.add(session)
        db.session.commit()
        return session

    def get_session(self, session_id: str) -> Optional[ChatSession]:
        return db.session.get(ChatSession, session_id)

    def get_user_sessions(self, user_id: str, page: int = 1, per_page: int = 20) -> Dict:
        pagination = ChatSession.query.filter_by(
            user_id=user_id, is_active=True
        ).order_by(desc(ChatSession.updated_at)).paginate(page=page, per_page=per_page, error_out=False)

        return {
            "sessions": [s.to_dict() for s in pagination.items],
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
        }

    def get_session_messages(self, session_id: str) -> List[Dict]:
        messages = ChatMessage.query.filter_by(
            session_id=session_id
        ).order_by(ChatMessage.created_at).all()
        return [m.to_dict() for m in messages]

    def delete_session(self, session_id: str) -> bool:
        session = db.session.get(ChatSession, session_id)
        if session is None:
            return False
        session.is_active = False
        db.session.commit()
        return True

    @staticmethod
    def _auto_update_title(session: ChatSession, query: str) -> None:
        if session.title != "新对话":
            return
        title = query.strip().replace("\n", " ")[:50]
        if len(query.strip()) > 50:
            title += "..."
        session.title = title
