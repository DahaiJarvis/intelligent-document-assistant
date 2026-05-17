"""
智能路由模块

本模块是用户查询的核心调度器，根据意图识别结果自动路由到不同的处理路径。

路由策略：
1. KNOWLEDGE_QA -> RAG问答路径：知识库检索 + LLM流式生成
2. TOOL_CALL -> Agent工具路径：快速路径/ReAct推理 + 工具调用
3. CHITCHAT -> 直接回复路径：LLM流式生成闲聊回复
4. UNKNOWN -> RAG问答路径（默认）

统一SSE事件格式：
- route: 路由决策信息
- sources: 检索到的来源
- content: 流式文本片段（打字机效果）
- thought/plan/act/observe/tool_result/respond: Agent推理过程
- done: 生成完成（含完整response和route_type）
- error: 错误信息

额外功能：
- 上下文感知查询改写：利用对话历史重写查询
- 用户行为记录：记录查询意图和路由选择，用于后续分析
"""

from typing import Any, Dict, Generator, List, Optional, Tuple

from app.core.intent_detector import IntentDetector, IntentType
from app.core.agent_graph import AgentGraph
from app.core.deep_fusion_retriever import DeepFusionRetriever
from app.core.llm_client import LLMClient
from app.core.tool_registry import AgentToolRegistry
from app.core.tracing import get_trace_id
from app.utils.logger import logger


def _get_prompt_manager():
    """获取PromptManager单例"""
    try:
        from app.core.prompt_manager import PromptManager
        pm = PromptManager.get_instance()
        if pm is None:
            import os
            prompts_dir = os.path.join(
                os.path.dirname(os.path.dirname(__file__)), "prompts"
            )
            prompts_dir = os.path.normpath(prompts_dir)
            pm = PromptManager(prompts_dir=prompts_dir)
        return pm
    except Exception as e:
        logger.warning("Failed to get PromptManager: %s", str(e))
        return None


class SmartRouter:
    """
    智能路由器 - 自动在RAG问答、Agent工具调用和闲聊之间路由

    路由策略：
    1. KNOWLEDGE_QA → RAG问答路径：知识库检索 + LLM流式生成
    2. TOOL_CALL → Agent工具路径：快速路径/ReAct推理 + 工具调用
    3. CHITCHAT → 直接回复路径：LLM流式生成闲聊回复
    4. UNKNOWN → RAG问答路径（默认）

    统一SSE事件格式：
    - route: 路由决策信息
    - sources: 检索到的来源
    - content: 流式文本片段（打字机效果）
    - thought/plan/act/observe/tool_result/respond: Agent推理过程
    - done: 生成完成（含完整response和route_type）
    - error: 错误信息
    """

    def __init__(
        self,
        llm: LLMClient,
        retriever: DeepFusionRetriever,
        tool_registry: AgentToolRegistry,
        max_iterations: int = 5,
    ):
        self._llm = llm
        self._retriever = retriever
        self._tool_registry = tool_registry
        self._agent_graph = AgentGraph(llm, tool_registry, max_iterations)
        IntentDetector.set_llm_client(llm)
        self._behavior_analyzer = None
        self._init_behavior_analyzer()

    def _init_behavior_analyzer(self) -> None:
        """初始化用户行为分析器"""
        try:
            from app.core.user_behavior_analyzer import UserBehaviorAnalyzer
            self._behavior_analyzer = UserBehaviorAnalyzer()
        except Exception as e:
            logger.warning("Failed to init UserBehaviorAnalyzer: %s", str(e))
            self._behavior_analyzer = None

    def _record_behavior(self, user_id: str, query: str, intent: str, kb_id: str = "", result_count: int = 0, duration_ms: int = 0) -> None:
        """记录用户查询行为"""
        if self._behavior_analyzer is None:
            return
        try:
            self._behavior_analyzer.record_query(
                user_id=user_id or "anonymous",
                query=query,
                intent=intent,
                kb_id=kb_id,
                result_count=result_count,
                duration_ms=duration_ms,
            )
        except Exception as e:
            logger.warning("Failed to record user behavior: %s", str(e))

    def route(
        self,
        query: str,
        knowledge_base_id: Optional[str] = None,
        document_ids: Optional[List[str]] = None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        has_files: bool = False,
        file_contexts: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """同步路由入口 - 根据意图识别结果路由到不同处理路径

        处理流程：
        1. 上下文感知查询改写（利用对话历史）
        2. 意图识别（IntentDetector）
        3. 根据意图路由到RAG/Agent/Chitchat路径
        4. 记录用户行为

        Args:
            query: 用户查询
            knowledge_base_id: 知识库ID
            document_ids: 指定文档ID列表
            user_id: 用户ID
            session_id: 会话ID
            has_files: 是否包含文件上下文
            file_contexts: 文件上下文列表

        Returns:
            包含response、sources、route_type等信息的字典
        """
        from app.core.tracing import Span

        with Span("smart_router.route", attributes={"query_length": len(query), "has_kb": knowledge_base_id is not None}):
            rewritten_query = self._rewrite_query_with_context(query, session_id)
            effective_query = rewritten_query or query
            intent, intent_info = IntentDetector.detect(effective_query, has_files=has_files, knowledge_base_id=knowledge_base_id)
            logger.info("SmartRouter: query='%s' rewritten='%s' → intent=%s, info=%s", query[:50], effective_query[:50] if rewritten_query else "N/A", intent.value, intent_info)

            self._record_behavior(
                user_id=user_id or "", query=effective_query,
                intent=intent.value, kb_id=knowledge_base_id or "",
            )

            if intent == IntentType.KNOWLEDGE_QA:
                return self._handle_rag_query(effective_query, knowledge_base_id, user_id, session_id, document_ids=document_ids, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info)
            elif intent == IntentType.TOOL_CALL:
                return self._handle_agent_query(effective_query, knowledge_base_id, user_id, session_id, intent_info=intent_info)
            elif intent == IntentType.CHITCHAT:
                return self._handle_chitchat(effective_query, user_id, session_id)
            else:
                return self._handle_rag_query(effective_query, knowledge_base_id, user_id, session_id, document_ids=document_ids, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info)

    def route_stream(
        self,
        query: str,
        knowledge_base_id: Optional[str] = None,
        document_ids: Optional[List[str]] = None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        has_files: bool = False,
        file_contexts: Optional[List[Dict]] = None,
    ) -> Generator[Dict[str, Any], None, None]:
        """流式路由入口 - 根据意图识别结果路由到不同处理路径，以SSE事件流返回

        与route()的区别：通过Generator逐步推送处理过程事件，
        前端可实时展示路由决策、检索结果、流式回答等。

        Args:
            同route()方法

        Yields:
            SSE事件字典，包含type和data字段
        """
        try:
            rewritten_query = self._rewrite_query_with_context(query, session_id)
            effective_query = rewritten_query or query
            intent, intent_info = IntentDetector.detect(effective_query, has_files=has_files, knowledge_base_id=knowledge_base_id)
            logger.info("SmartRouter stream: query='%s' rewritten='%s' → intent=%s, info=%s", query[:50], effective_query[:50] if rewritten_query else "N/A", intent.value, intent_info)

            self._record_behavior(
                user_id=user_id or "", query=effective_query,
                intent=intent.value, kb_id=knowledge_base_id or "",
            )

            yield {"type": "route", "data": {"intent": intent.value, "info": intent_info}}

            if intent == IntentType.KNOWLEDGE_QA:
                yield from self._handle_rag_query_stream(effective_query, knowledge_base_id, user_id, session_id, document_ids=document_ids, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info)
            elif intent == IntentType.TOOL_CALL:
                yield from self._handle_agent_query_stream(effective_query, knowledge_base_id, user_id, session_id, intent_info=intent_info)
            elif intent == IntentType.CHITCHAT:
                yield from self._handle_chitchat_stream(effective_query, user_id, session_id)
            else:
                yield from self._handle_rag_query_stream(effective_query, knowledge_base_id, user_id, session_id, document_ids=document_ids, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info)
        except Exception as e:
            logger.error("SmartRouter stream error: %s", str(e), exc_info=True)
            yield {"type": "error", "data": {"message": f"处理过程中出现错误: {str(e)}"}}

    def _handle_rag_query(
        self, query: str, knowledge_base_id: Optional[str], user_id: Optional[str], session_id: Optional[str], document_ids: Optional[List[str]] = None, has_files: bool = False, file_contexts: Optional[List[Dict]] = None, intent_info: Optional[Dict] = None
    ) -> Dict[str, Any]:
        is_kb_metadata = intent_info and intent_info.get("is_kb_metadata")

        if is_kb_metadata and knowledge_base_id:
            kb_meta_result = self._handle_kb_metadata_query(query, knowledge_base_id)
            if kb_meta_result:
                return kb_meta_result

        sources = []
        context = ""
        has_degradation = False

        if document_ids:
            doc_result = self._load_document_chunks_directly(document_ids)
            if doc_result:
                context = doc_result["context"]
                sources = doc_result["sources"]
            else:
                logger.warning("Direct load document chunks failed for docs: %s, falling back to retrieval", document_ids)
                filter_metadata = {"document_id": document_ids[0]} if len(document_ids) == 1 else {"document_id": {"$in": document_ids}}
                context, sources, has_degradation = self._retrieve_from_knowledge_base(
                    query, knowledge_base_id, user_id, has_files, filter_metadata, top_k=20,
                )
        else:
            prev_context = self._get_previous_rag_context(session_id)
            if prev_context:
                context = prev_context["context"]
                sources = prev_context["sources"]
            else:
                context, sources, has_degradation = self._retrieve_from_knowledge_base(
                    query, knowledge_base_id, user_id, has_files,
                )

        file_context_str = self._build_file_context(file_contexts)
        prompt = self._build_rag_prompt(query, context, file_context_str, has_degradation=has_degradation)
        messages = [{"role": "user", "content": prompt}]
        result = self._llm.chat(messages, temperature=0.7)

        return {
            "response": result.get("content", ""),
            "route_type": "rag",
            "sources": sources,
            "token_count": result.get("total_tokens", 0),
            "trace_id": get_trace_id(),
        }

    def _handle_rag_query_stream(
        self, query: str, knowledge_base_id: Optional[str], user_id: Optional[str], session_id: Optional[str], document_ids: Optional[List[str]] = None, has_files: bool = False, file_contexts: Optional[List[Dict]] = None, intent_info: Optional[Dict] = None
    ) -> Generator[Dict[str, Any], None, None]:
        is_kb_metadata = intent_info and intent_info.get("is_kb_metadata")

        if is_kb_metadata and knowledge_base_id:
            yield from self._handle_kb_metadata_query_stream(query, knowledge_base_id)
            return

        sources = []
        context = ""
        has_degradation = False

        if document_ids:
            doc_result = self._load_document_chunks_directly(document_ids)
            if doc_result:
                context = doc_result["context"]
                sources = doc_result["sources"]
                yield {"type": "sources", "data": sources}
            else:
                logger.warning("Direct load document chunks failed for docs: %s, falling back to retrieval", document_ids)
                filter_metadata = {"document_id": document_ids[0]} if len(document_ids) == 1 else {"document_id": {"$in": document_ids}}
                context, sources, has_degradation = self._retrieve_from_knowledge_base(
                    query, knowledge_base_id, user_id, has_files, filter_metadata, top_k=20,
                )
                yield {"type": "sources", "data": sources}
        else:
            prev_context = self._get_previous_rag_context(session_id)
            if prev_context:
                context = prev_context["context"]
                sources = prev_context["sources"]
                yield {"type": "sources", "data": sources}
            else:
                context, sources, has_degradation = self._retrieve_from_knowledge_base(
                    query, knowledge_base_id, user_id, has_files,
                )
                yield {"type": "sources", "data": sources}

        file_context_str = self._build_file_context(file_contexts)
        prompt = self._build_rag_prompt(query, context, file_context_str, has_degradation=has_degradation)
        messages = [{"role": "user", "content": prompt}]

        full_response = ""
        try:
            for chunk in self._llm.chat_stream(messages, temperature=0.7):
                full_response += chunk
                yield {"type": "content", "data": {"text": chunk}}
        except Exception as e:
            logger.error("RAG stream generation failed: %s", str(e))
            if not full_response:
                full_response = "抱歉，生成回答时出现错误，请稍后重试。"
                yield {"type": "content", "data": {"text": full_response}}

        yield {"type": "done", "data": {"response": full_response, "route_type": "rag", "sources": sources}}

    def _handle_kb_metadata_query(
        self, query: str, knowledge_base_id: str,
    ) -> Optional[Dict[str, Any]]:
        """
        处理知识库元数据查询（如'有几个文档'、'有哪些文档'等）

        直接从数据库查询知识库的文档列表，构造上下文给LLM，
        返回文档级sources而非chunk级。

        Args:
            query: 用户查询
            knowledge_base_id: 知识库ID

        Returns:
            包含response、sources等的字典，或None
        """
        try:
            from app import db
            from app.models.knowledge_base import KnowledgeBase
            from app.models.document import Document

            kb = db.session.query(KnowledgeBase).filter(
                KnowledgeBase.id == knowledge_base_id,
            ).first()
            if not kb:
                return None

            documents = db.session.query(Document).filter(
                Document.knowledge_base_id == knowledge_base_id,
                Document.status == "completed",
            ).order_by(Document.created_at).all()

            kb_info = (
                f"知识库名称：{kb.name}\n"
                f"知识库描述：{kb.description or '无'}\n"
                f"文档总数：{len(documents)}\n"
                f"总分块数：{kb.total_chunks}\n"
                f"文档列表：\n"
            )
            for i, doc in enumerate(documents):
                file_size_mb = round(doc.file_size / (1024 * 1024), 1) if doc.file_size else 0
                kb_info += f"  {i + 1}. {doc.original_filename}（类型: {doc.file_type}，大小: {file_size_mb}MB，分块数: {doc.chunk_count}，状态: {doc.status}）\n"

            prompt = None
            pm = _get_prompt_manager()
            if pm:
                try:
                    prompt = pm.render(
                        "rag.kb_metadata_query",
                        {"kb_info": kb_info, "query": query},
                    )
                except Exception as e:
                    logger.warning("PromptManager render failed for kb_metadata_query: %s", str(e))
            if not prompt:
                prompt = (
                    f"以下是知识库的详细信息：\n\n"
                    f"{kb_info}\n"
                    f"用户问题：{query}\n\n"
                    f"请根据以上知识库信息准确回答用户的问题。如果用户问文档数量，请直接给出准确数字。如果用户问文档列表，请列出所有文档名称。"
                )
            messages = [{"role": "user", "content": prompt}]
            result = self._llm.chat(messages, temperature=0.3)

            sources = []
            for doc in documents:
                sources.append({
                    "id": doc.id,
                    "content": f"文档: {doc.original_filename}，类型: {doc.file_type}，分块数: {doc.chunk_count}",
                    "metadata": {
                        "filename": doc.original_filename,
                        "document_id": doc.id,
                        "file_type": doc.file_type,
                        "chunk_count": doc.chunk_count,
                        "status": doc.status,
                    },
                    "score": 1.0,
                    "source": "kb_metadata",
                })

            return {
                "response": result.get("content", ""),
                "route_type": "rag",
                "sources": sources,
                "token_count": result.get("total_tokens", 0),
                "trace_id": get_trace_id(),
            }
        except Exception as e:
            logger.error("KB metadata query failed: %s", str(e))
            return None

    def _handle_kb_metadata_query_stream(
        self, query: str, knowledge_base_id: str,
    ) -> Generator[Dict[str, Any], None, None]:
        """
        流式处理知识库元数据查询

        与_handle_kb_metadata_query逻辑相同，但以流式方式输出。
        """
        try:
            from app import db
            from app.models.knowledge_base import KnowledgeBase
            from app.models.document import Document

            kb = db.session.query(KnowledgeBase).filter(
                KnowledgeBase.id == knowledge_base_id,
            ).first()
            if not kb:
                yield {"type": "content", "data": {"text": "未找到该知识库信息。"}}
                yield {"type": "done", "data": {"response": "未找到该知识库信息。", "route_type": "rag", "sources": []}}
                return

            documents = db.session.query(Document).filter(
                Document.knowledge_base_id == knowledge_base_id,
                Document.status == "completed",
            ).order_by(Document.created_at).all()

            sources = []
            for doc in documents:
                sources.append({
                    "id": doc.id,
                    "content": f"文档: {doc.original_filename}，类型: {doc.file_type}，分块数: {doc.chunk_count}",
                    "metadata": {
                        "filename": doc.original_filename,
                        "document_id": doc.id,
                        "file_type": doc.file_type,
                        "chunk_count": doc.chunk_count,
                        "status": doc.status,
                    },
                    "score": 1.0,
                    "source": "kb_metadata",
                })

            yield {"type": "sources", "data": sources}

            kb_info = (
                f"知识库名称：{kb.name}\n"
                f"知识库描述：{kb.description or '无'}\n"
                f"文档总数：{len(documents)}\n"
                f"总分块数：{kb.total_chunks}\n"
                f"文档列表：\n"
            )
            for i, doc in enumerate(documents):
                file_size_mb = round(doc.file_size / (1024 * 1024), 1) if doc.file_size else 0
                kb_info += f"  {i + 1}. {doc.original_filename}（类型: {doc.file_type}，大小: {file_size_mb}MB，分块数: {doc.chunk_count}，状态: {doc.status}）\n"

            prompt = (
                f"以下是知识库的详细信息：\n\n"
                f"{kb_info}\n"
                f"用户问题：{query}\n\n"
                f"请根据以上知识库信息准确回答用户的问题。如果用户问文档数量，请直接给出准确数字。如果用户问文档列表，请列出所有文档名称。"
            )
            messages = [{"role": "user", "content": prompt}]

            full_response = ""
            try:
                for chunk in self._llm.chat_stream(messages, temperature=0.3):
                    full_response += chunk
                    yield {"type": "content", "data": {"text": chunk}}
            except Exception as e:
                logger.error("KB metadata stream generation failed: %s", str(e))
                if not full_response:
                    full_response = "抱歉，生成回答时出现错误，请稍后重试。"
                    yield {"type": "content", "data": {"text": full_response}}

            yield {"type": "done", "data": {"response": full_response, "route_type": "rag", "sources": sources}}

        except Exception as e:
            logger.error("KB metadata query stream failed: %s", str(e))
            yield {"type": "error", "data": {"message": f"处理知识库信息查询时出现错误: {str(e)}"}}

    def _handle_agent_query(
        self, query: str, knowledge_base_id: Optional[str], user_id: Optional[str], session_id: Optional[str], intent_info: Optional[Dict] = None
    ) -> Dict[str, Any]:
        result = self._agent_graph.run(
            query=query,
            user_id=user_id,
            session_id=session_id,
            knowledge_base_id=knowledge_base_id,
            intent_info=intent_info,
        )
        result["route_type"] = "agent"
        result["trace_id"] = get_trace_id()
        return result

    def _handle_agent_query_stream(
        self, query: str, knowledge_base_id: Optional[str], user_id: Optional[str], session_id: Optional[str], intent_info: Optional[Dict] = None
    ) -> Generator[Dict[str, Any], None, None]:
        for event in self._agent_graph.run_stream(
            query=query,
            user_id=user_id,
            session_id=session_id,
            knowledge_base_id=knowledge_base_id,
            intent_info=intent_info,
        ):
            yield event

    def _handle_chitchat(
        self, query: str, user_id: Optional[str], session_id: Optional[str]
    ) -> Dict[str, Any]:
        messages = self._build_chitchat_messages(query, session_id)
        result = self._llm.chat(messages, temperature=0.9)
        return {
            "response": result.get("content", ""),
            "route_type": "chitchat",
            "sources": [],
            "token_count": result.get("total_tokens", 0),
            "trace_id": get_trace_id(),
        }

    def _handle_chitchat_stream(
        self, query: str, user_id: Optional[str], session_id: Optional[str]
    ) -> Generator[Dict[str, Any], None, None]:
        messages = self._build_chitchat_messages(query, session_id)
        full_response = ""
        try:
            for chunk in self._llm.chat_stream(messages, temperature=0.9):
                full_response += chunk
                yield {"type": "content", "data": {"text": chunk}}
        except Exception as e:
            logger.error("Chitchat stream generation failed: %s", str(e))
            if not full_response:
                full_response = "你好！有什么我可以帮你的吗？"
                yield {"type": "content", "data": {"text": full_response}}

        yield {"type": "done", "data": {"response": full_response, "route_type": "chitchat"}}

    def _build_chitchat_messages(self, query: str, session_id: Optional[str]) -> List[Dict[str, str]]:
        """
        构建闲聊消息列表，包含会话历史以支持上下文理解

        Args:
            query: 当前用户查询
            session_id: 会话ID

        Returns:
            消息列表
        """
        from datetime import datetime
        now = datetime.now()
        weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
        date_info = f"当前日期：{now.strftime('%Y年%m月%d日')}（{weekdays[now.weekday()]}）"

        chitchat_system = None
        pm = _get_prompt_manager()
        if pm:
            try:
                chitchat_system = pm.render(
                    "rag.chitchat_system",
                    {"date_info": date_info},
                )
            except Exception as e:
                logger.warning("PromptManager render failed for chitchat_system: %s", str(e))
        if not chitchat_system:
            chitchat_system = f"你是一个友好的智能助手，请简洁地回复用户。注意参考对话上下文理解用户的意图。\n{date_info}"

        messages = [
            {"role": "system", "content": chitchat_system},
        ]

        if session_id:
            history = self._get_recent_conversation(session_id, limit=6)
            for msg in history[:-1] if len(history) > 1 else []:
                role = msg["role"]
                if role in ("user", "assistant"):
                    messages.append({"role": role, "content": msg["content"]})

        messages.append({"role": "user", "content": query})
        return messages

    def _retrieve_from_knowledge_base(
        self,
        query: str,
        knowledge_base_id: Optional[str],
        user_id: Optional[str],
        has_files: bool,
        filter_metadata: Optional[Dict] = None,
        top_k: int = 5,
    ) -> Tuple[str, List[Dict[str, Any]], bool]:
        """
        从知识库检索相关内容

        Args:
            query: 用户查询
            knowledge_base_id: 知识库ID
            user_id: 用户ID
            has_files: 是否包含文件
            filter_metadata: 元数据过滤条件
            top_k: 返回结果数量

        Returns:
            (context, sources, has_degradation) 元组
        """
        context = ""
        sources = []
        has_degradation = False

        kb_ids = self._resolve_kb_ids(knowledge_base_id, user_id, has_files)
        if kb_ids:
            try:
                all_results = []
                for kb_id in kb_ids:
                    results = self._retriever.retrieve(kb_id, query, top_k=top_k, filter_metadata=filter_metadata)
                    all_results.extend(results)
                has_degradation, all_results = self._filter_degradation_marker(all_results)
                all_results.sort(key=lambda x: x.get("score", 0), reverse=True)
                sources = all_results[:10]
                context = "\n\n".join(
                    f"[来源{i+1}] {r.get('content', '')}" for i, r in enumerate(sources)
                )
            except Exception as e:
                logger.error("RAG retrieval failed: %s", str(e))

        return context, sources, has_degradation

    def _load_document_chunks_directly(self, document_ids: List[str]) -> Optional[Dict[str, Any]]:
        """
        直接加载指定文档的全部chunk内容

        当用户明确指定了文档时，跳过检索流程，直接从向量存储中
        按ID获取该文档的所有chunk，确保文档内容完整传递给LLM。

        Args:
            document_ids: 文档ID列表

        Returns:
            包含context和sources的字典，或None
        """
        try:
            from app import db
            from app.models.chunk_registry import ChunkRegistry

            chunks = ChunkRegistry.query.filter(
                ChunkRegistry.document_id.in_(document_ids),
                ChunkRegistry.index_status == "indexed",
            ).order_by(ChunkRegistry.chunk_index).all()

            if not chunks:
                logger.warning("No indexed chunks found for documents: %s", document_ids)
                return None

            vector_ids = [c.vector_id for c in chunks if c.vector_id]
            if not vector_ids:
                logger.warning("No vector_ids found for documents: %s", document_ids)
                return None

            from app.core.vector_store import VectorStore
            vector_store = VectorStore.get_instance()
            doc_contents = vector_store.get_documents_by_ids(
                chunks[0].knowledge_base_id, vector_ids,
            )

            if not doc_contents:
                logger.warning("Vector store returned empty for documents: %s", document_ids)
                return None

            vector_id_to_chunk_index = {c.vector_id: c.chunk_index for c in chunks if c.vector_id}
            doc_contents.sort(key=lambda d: vector_id_to_chunk_index.get(d.get("id", ""), 0))

            sources = []
            context_parts = []
            for i, doc_data in enumerate(doc_contents):
                content = doc_data.get("content", "")
                if not content:
                    continue
                sources.append({
                    "id": doc_data.get("id", ""),
                    "content": content,
                    "metadata": doc_data.get("metadata", {}),
                    "score": 1.0,
                    "source": "direct_load",
                })
                context_parts.append(f"[来源{i+1}] {content}")

            if not context_parts:
                return None

            logger.info(
                "Direct loaded %d chunks for documents: %s",
                len(context_parts), document_ids,
            )
            return {
                "context": "\n\n".join(context_parts),
                "sources": sources,
            }
        except Exception as e:
            logger.error("Direct load document chunks failed: %s", str(e))
            return None

    def _rewrite_query_with_context(self, query: str, session_id: Optional[str]) -> Optional[str]:
        """
        基于会话历史的上下文感知查询改写

        当用户输入简短追问（如"今天呢？"、"还有吗"、"详细说说"）时，
        利用会话历史将追问改写为完整问题，使意图检测和后续处理更准确。

        改写策略：
        1. 快速判断：查询长度<=15且包含追问指示词时触发改写
        2. 意图延续：上一轮是TOOL_CALL时，追问大概率延续相同意图
        3. LLM改写：将最近2轮对话历史+当前查询交给LLM，生成完整问题

        Args:
            query: 原始用户查询
            session_id: 会话ID

        Returns:
            改写后的查询，或None（无需改写）
        """
        if not session_id or not query or not query.strip():
            return None

        if len(query.strip()) > 15:
            return None

        follow_indicators = ["呢", "吗", "吧", "还有", "也", "再", "那", "然后",
                             "接着", "继续", "详细", "具体", "更多", "其他",
                             "怎么样", "如何", "什么", "哪个", "多少"]
        has_indicator = any(ind in query for ind in follow_indicators)
        if not has_indicator:
            return None

        history = self._get_recent_conversation(session_id, limit=4)
        if not history:
            return None

        last_route_type = history[-1].get("route_type") if history else None
        if last_route_type in ("agent", "chitchat"):
            pass

        rewritten = self._llm_rewrite_query(query, history)
        if rewritten and rewritten.strip() != query.strip():
            logger.info("Query rewritten: '%s' → '%s'", query, rewritten)
            return rewritten

        return None

    def _get_recent_conversation(self, session_id: str, limit: int = 4) -> List[Dict[str, str]]:
        """
        获取最近几轮对话历史

        Args:
            session_id: 会话ID
            limit: 最多获取的消息条数

        Returns:
            对话历史列表，每条包含role、content、route_type
        """
        try:
            from app.models.chat import ChatMessage

            messages = ChatMessage.query.filter(
                ChatMessage.session_id == session_id,
            ).order_by(ChatMessage.created_at.desc()).limit(limit).all()

            if not messages:
                return []

            messages.reverse()

            result = []
            for msg in messages:
                content = msg.content or ""
                if len(content) > 200:
                    content = content[:200] + "..."
                result.append({
                    "role": msg.role,
                    "content": content,
                    "route_type": msg.route_type or "",
                })
            return result
        except Exception as e:
            logger.error("Get recent conversation failed: %s", str(e))
            return []

    def _llm_rewrite_query(self, query: str, history: List[Dict[str, str]]) -> Optional[str]:
        """
        使用LLM基于对话历史改写追问为完整问题

        Args:
            query: 原始追问
            history: 对话历史

        Returns:
            改写后的完整问题，或None
        """
        try:
            history_text = ""
            for msg in history:
                role_label = "用户" if msg["role"] == "user" else "助手"
                route_info = f"（通过{msg['route_type']}回答）" if msg.get("route_type") and msg["role"] == "assistant" else ""
                history_text += f"{role_label}{route_info}: {msg['content']}\n"

            from datetime import datetime
            now = datetime.now()
            weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
            date_info = f"当前日期：{now.strftime('%Y年%m月%d日')}（{weekdays[now.weekday()]}）"

            prompt = (
                "根据以下对话历史，将用户的最新追问改写为一个完整的、独立的问题。\n"
                f"{date_info}\n"
                "改写要求：\n"
                "1. 补全追问中省略的主语、宾语、时间、地点等关键信息\n"
                "2. 保持用户原始意图不变\n"
                "3. 只输出改写后的问题，不要任何解释\n"
                "4. 如果追问本身已经是完整问题，原样输出即可\n"
                "5. 涉及相对日期（今天/明天/昨天等）时，根据当前日期转换为绝对日期\n\n"
                f"对话历史：\n{history_text}\n"
                f"用户追问：{query}\n\n"
                "改写后的完整问题："
            )

            messages = [{"role": "user", "content": prompt}]
            result = self._llm.chat(messages, temperature=0.1, max_tokens=150)

            rewritten = result.get("content", "").strip()
            if not rewritten:
                return None

            rewritten = rewritten.strip('"\'""''')
            if len(rewritten) > 100:
                rewritten = rewritten[:100]

            return rewritten
        except Exception as e:
            logger.error("LLM rewrite query failed: %s", str(e))
            return None

    def _get_previous_rag_context(self, session_id: Optional[str]) -> Optional[Dict[str, Any]]:
        """
        获取上一轮RAG对话的上下文，用于追问场景复用

        当用户在对话中追问（如"给我个摘要"、"详细说说"等），
        从数据库中查询上一轮assistant消息的sources，
        重建context传递给LLM，避免重新检索导致结果不一致。

        Args:
            session_id: 会话ID

        Returns:
            包含context和sources的字典，或None
        """
        if not session_id:
            return None

        try:
            from app.models.chat import ChatMessage

            last_assistant_msg = ChatMessage.query.filter(
                ChatMessage.session_id == session_id,
                ChatMessage.role == "assistant",
                ChatMessage.route_type == "rag",
            ).order_by(ChatMessage.created_at.desc()).first()

            if not last_assistant_msg or not last_assistant_msg.sources:
                return None

            import json
            try:
                prev_sources = json.loads(last_assistant_msg.sources)
            except (json.JSONDecodeError, TypeError):
                return None

            if not prev_sources or not isinstance(prev_sources, list):
                return None

            context_parts = []
            sources = []
            for i, s in enumerate(prev_sources):
                content = s.get("content", "") if isinstance(s, dict) else ""
                if not content:
                    continue
                sources.append(s)
                context_parts.append(f"[来源{i+1}] {content}")

            if not context_parts:
                return None

            logger.info(
                "Reused previous RAG context: %d sources from session %s",
                len(context_parts), session_id,
            )
            return {
                "context": "\n\n".join(context_parts),
                "sources": sources,
            }
        except Exception as e:
            logger.error("Get previous RAG context failed: %s", str(e))
            return None

    @staticmethod
    def _build_file_context(file_contexts: Optional[List[Dict]] = None) -> str:
        if not file_contexts:
            return ""
        parts = []
        for fc in file_contexts:
            filename = fc.get("filename", "未知文件")
            content = fc.get("content", "")
            if content:
                parts.append(f"【文件: {filename}】\n{content}")
        return "\n\n".join(parts)

    @staticmethod
    def _filter_degradation_marker(results: List[Dict[str, Any]]) -> tuple:
        """
        过滤Self-RAG降级标记，返回(是否降级, 过滤后结果)

        当检索结果中包含degradation_marker时，表示Self-RAG评估
        检索相关性不足，需要提示LLM避免幻觉。
        """
        has_degradation = any(
            r.get("id") == "degradation_marker"
            or r.get("metadata", {}).get("type") == "system_degradation"
            for r in results
        )
        filtered = [
            r for r in results
            if r.get("id") != "degradation_marker"
            and r.get("metadata", {}).get("type") != "system_degradation"
        ]
        return has_degradation, filtered

    @staticmethod
    def _build_rag_prompt(query: str, context: str, file_context: str = "", has_degradation: bool = False) -> str:
        sections = []

        if file_context:
            sections.append(f"用户上传的文件内容：\n{file_context}")

        if context:
            sections.append(f"知识库检索结果：\n{context}")

        pm = _get_prompt_manager()
        if pm:
            try:
                if has_degradation:
                    if sections:
                        ref_text = "\n\n".join(sections)
                        return pm.render(
                            "rag.answer_generation",
                            {"ref_text": ref_text, "query": query},
                            variant="degradation",
                        )
                    return pm.render(
                        "rag.answer_generation",
                        {"query": query},
                        variant="degradation_no_context",
                    )
                if sections:
                    ref_text = "\n\n".join(sections)
                    return pm.render(
                        "rag.answer_generation",
                        {"ref_text": ref_text, "query": query},
                    )
                return pm.render(
                    "rag.answer_generation",
                    {"query": query},
                    variant="no_context",
                )
            except Exception as e:
                logger.warning("PromptManager render failed, falling back to hardcoded: %s", str(e))

        if has_degradation:
            if sections:
                ref_text = "\n\n".join(sections)
                return (
                    f"请基于以下参考资料回答用户问题。\n\n"
                    f"重要提示：当前检索结果与您的问题相关性较低，以下参考资料可能不能直接回答您的问题。"
                    f"请优先明确告知用户未找到直接相关的信息，然后可以基于参考资料中可能相关的部分进行推测性回答，"
                    f"但必须明确标注哪些是推测内容。切勿基于不相关内容编造答案。\n\n"
                    f"{ref_text}\n\n"
                    f"用户问题：{query}\n\n"
                    f"请给出诚实、准确的回答。"
                )
            return (
                f"用户问题：{query}\n\n"
                f"当前没有检索到与您问题相关的知识库内容。"
                f"请明确告知用户未找到相关信息，避免编造答案。"
                f"如果可以根据通用知识回答，请明确说明这是基于通用知识而非知识库内容。"
            )

        if sections:
            ref_text = "\n\n".join(sections)
            return (
                f"请基于以下参考资料回答用户问题。如果参考资料中没有相关信息，请明确说明。\n\n"
                f"{ref_text}\n\n"
                f"用户问题：{query}\n\n"
                f"请给出准确、完整的回答，并在适当位置引用来源编号（如[来源1]）或文件名。"
            )
        return (
            f"用户问题：{query}\n\n"
            f"请根据你的知识回答。请注意，当前没有检索到相关的知识库内容，"
            f"回答可能不够准确。如果不确定，请明确说明。"
        )

    def _resolve_kb_ids(self, knowledge_base_id: Optional[str], user_id: Optional[str], has_files: bool) -> List[str]:
        kb_ids = []
        if knowledge_base_id:
            kb_ids.append(knowledge_base_id)
        elif has_files and user_id:
            try:
                from app import db
                from app.models.knowledge_base import KnowledgeBase
                user_kbs = db.session.query(KnowledgeBase.id).filter(
                    KnowledgeBase.owner_id == user_id
                ).all()
                kb_ids = [str(kb.id) for kb in user_kbs]
                if kb_ids:
                    logger.info("has_files=True but no kb_id, using user's %d knowledge bases: %s", len(kb_ids), kb_ids)
            except Exception as e:
                logger.error("Failed to resolve user knowledge bases: %s", str(e))
        return kb_ids
