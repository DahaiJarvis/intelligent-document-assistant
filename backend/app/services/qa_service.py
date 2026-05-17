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
from typing import Any, Dict, Generator, List, Optional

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

    def _async_evaluate_quality(self, app, message_id: str, query: str, context: str, answer: str):
        """
        异步执行质量评估，更新消息的quality_score和quality_level

        在后台线程中执行，不阻塞主请求响应
        需要手动推送Flask应用上下文
        """
        with app.app_context():
            try:
                from app.core.quality_evaluator import (
                    QualityScorer, KeywordDetector, ContentSafetyChecker,
                    SemanticSimilarityAnalyzer, LLMJudgeEvaluator,
                )

                scorer = QualityScorer()
                keyword_detector = KeywordDetector()
                safety_checker = ContentSafetyChecker()
                similarity_analyzer = SemanticSimilarityAnalyzer()
                llm_judge = LLMJudgeEvaluator()

                step1 = keyword_detector.detect(answer)
                step2 = safety_checker.check(answer)

                safety_score = scorer.calculate_safety_score(
                    compliance_passed=step2["passed"],
                    sensitive_detected=not step2["passed"],
                )

                if not step2["passed"] and safety_score < 60:
                    overall_score = 0.0
                    quality_level = "E"
                    quality_details = {
                        "safety_score": safety_score,
                        "sensitive_flags": step2.get("flags", []),
                        "reason": "内容安全检测未通过",
                    }
                else:
                    sim_aq = similarity_analyzer.calculate_answer_question_similarity(answer, query)
                    sim_ac = similarity_analyzer.calculate_answer_context_similarity(answer, context or answer)
                    min_sim = min(sim_aq, sim_ac)

                    llm_result = None
                    if llm_judge.should_trigger(similarity=min_sim):
                        llm_result = llm_judge.evaluate(query, context or answer, answer)

                    accuracy = self._compute_accuracy(scorer, step1, sim_ac, llm_result)
                    relevance = self._compute_relevance(scorer, sim_aq, llm_result)
                    completeness = self._compute_completeness(scorer, answer, step1)
                    clarity = self._compute_clarity(scorer, answer, step1)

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
                    }
                    if llm_result and "error" not in llm_result:
                        quality_details["llm_scores"] = {
                            k: v for k, v in llm_result.items() if k != "reason"
                        }
                        if "reason" in llm_result:
                            quality_details["llm_reason"] = llm_result["reason"]

                msg = db.session.get(ChatMessage, message_id)
                if msg:
                    msg.quality_score = round(overall_score, 1)
                    msg.quality_level = quality_level
                    msg.quality_details = json.dumps(quality_details, ensure_ascii=False)
                    db.session.commit()
                    logger.info(
                        "Quality evaluation done: message_id=%s, score=%.1f, level=%s",
                        message_id, overall_score, quality_level,
                    )
            except Exception as e:
                logger.warning("Async quality evaluation failed for message_id=%s: %s", message_id, str(e), exc_info=True)

    @staticmethod
    def _compute_accuracy(scorer, step1, sim_ac, llm_result):
        """计算准确性维度得分"""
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
    def _compute_completeness(scorer, answer, step1):
        """计算完整性维度得分"""
        text_len = len(answer) if answer else 0
        if text_len < 20:
            info_coverage = 20.0
            answer_completeness = 20.0
        elif text_len < 50:
            info_coverage = 50.0
            answer_completeness = 50.0
        elif text_len < 100:
            info_coverage = 70.0
            answer_completeness = 65.0
        else:
            info_coverage = 85.0
            answer_completeness = 80.0

        if step1.get("refusal_detected"):
            info_coverage *= 0.3
            answer_completeness *= 0.3

        return scorer.calculate_completeness_score(info_coverage, answer_completeness)

    @staticmethod
    def _compute_clarity(scorer, answer, step1):
        """计算清晰度维度得分"""
        text_len = len(answer) if answer else 0
        logic_coherence = 75.0
        readability = 75.0

        if text_len > 50:
            logic_coherence = 80.0
            readability = 80.0
        if text_len > 200:
            logic_coherence = 85.0
            readability = 82.0

        if step1.get("details", {}).get("repetition_ratio", 0) > 0.2:
            logic_coherence *= 0.8
            readability *= 0.7

        return scorer.calculate_clarity_score(logic_coherence, readability)

    def _trigger_quality_evaluation(self, message_id: str, query: str, context: str, answer: str):
        """触发异步质量评估"""
        app = current_app._get_current_object()
        thread = threading.Thread(
            target=self._async_evaluate_quality,
            args=(app, message_id, query, context, answer),
            daemon=True,
        )
        thread.start()

    def ask(
        self,
        query: str,
        user_id: str,
        knowledge_base_id: Optional[str] = None,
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
            knowledge_base_id: 知识库ID
            session_id: 会话ID

        Returns:
            包含response、sources、route_type等信息的字典
        """
        from app.core.tracing import Span

        with Span("qa_service.ask", attributes={"user_id": user_id, "has_kb": knowledge_base_id is not None}):
            return self._ask_impl(
                query, user_id, knowledge_base_id, session_id,
                has_files, file_contexts, document_ids,
            )

    def _ask_impl(
        self,
        query: str,
        user_id: str,
        knowledge_base_id: Optional[str] = None,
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
            token_usage = TokenUsage(
                user_id=user_id,
                session_id=session_id,
                model_name=current_app.config.get("DASHSCOPE_MODEL_NAME", "qwen-plus"),
                prompt_tokens=0,
                completion_tokens=result.get("token_count", 0),
                total_tokens=result.get("token_count", 0),
                request_type=result.get("route_type", "qa"),
            )
            db.session.add(token_usage)

        db.session.commit()

        self._trigger_quality_evaluation(
            message_id=assistant_message.id,
            query=sanitized_query,
            context=result.get("response", ""),
            answer=result.get("response", ""),
        )

        response_text = result.get("response", "")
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
        knowledge_base_id: Optional[str] = None,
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
        stream_error = False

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
                    yield event
                elif event_type == "sources":
                    sources = event_data
                    yield event
                elif event_type == "content":
                    text = event_data.get("text", "")
                    full_response += text
                    yield event
                elif event_type == "done":
                    route_type = event_data.get("route_type", route_type)
                    if event_data.get("sources"):
                        sources = event_data["sources"]
                    yield event
                elif event_type == "error":
                    stream_error = True
                    yield event
                else:
                    yield event
        except Exception as e:
            logger.error("Stream generation failed: %s", str(e), exc_info=True)
            if not full_response:
                full_response = "抱歉，生成回答时出现错误，请稍后重试。"
                yield {"type": "content", "data": {"text": full_response}}
            yield {"type": "done", "data": {"route_type": route_type}}
            stream_error = True

        try:
            filtered_full_response, filter_stats = self._defense_pipeline.filter_output(full_response)
            if any(filter_stats.values()):
                logger.info("Stream output filtered: %s", filter_stats)

            sources_json = json.dumps(sources, ensure_ascii=False)
            retrieval_source_types = list(set(
                s.get("source", "unknown") for s in sources if isinstance(s, dict)
            ))
            retrieval_sources_json = json.dumps(retrieval_source_types, ensure_ascii=False)
            assistant_message = ChatMessage(
                session_id=session_id,
                role="assistant",
                content=filtered_full_response,
                sources=sources_json,
                route_type=route_type,
                retrieval_sources=retrieval_sources_json,
            )
            db.session.add(assistant_message)

            llm_stats = self._llm.get_stats()
            estimated_tokens = len(full_response) // 2
            token_usage = TokenUsage(
                user_id=user_id,
                session_id=session_id,
                model_name=current_app.config.get("DASHSCOPE_MODEL_NAME", "qwen-plus"),
                prompt_tokens=0,
                completion_tokens=estimated_tokens,
                total_tokens=estimated_tokens,
                request_type=route_type,
            )
            db.session.add(token_usage)

            db.session.commit()

            self._trigger_quality_evaluation(
                message_id=assistant_message.id,
                query=sanitized_query,
                context=filtered_full_response,
                answer=filtered_full_response,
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
