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

使用示例：
    router = SmartRouter(llm, retriever, tool_registry)
    
    # 同步调用
    result = router.route("什么是机器学习", knowledge_base_id="kb_123")
    
    # 流式调用
    for event in router.route_stream("今天天气如何"):
        print(event)
"""

from typing import Any, Dict, Generator, List, Optional, Tuple, Union
import json

from app.core.intent_detector import IntentDetector, IntentType
from app.core.agent_graph import AgentGraph
from app.core.deep_fusion_retriever import DeepFusionRetriever
from app.core.llm_client import LLMClient
from app.core.tool_registry import AgentToolRegistry
from app.core.tracing import get_trace_id
from app.utils.logger import logger
from app.utils.helpers import get_prompt_manager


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

    内部组件：
        _llm: LLM客户端，用于生成回答和意图识别
        _retriever: 深度融合检索器，用于知识库检索
        _tool_registry: 工具注册表，用于Agent工具调用
        _agent_graph: Agent推理图，执行ReAct流程
        _behavior_analyzer: 用户行为分析器，记录查询行为
    """

    def __init__(
        self,
        llm: LLMClient,
        retriever: DeepFusionRetriever,
        tool_registry: AgentToolRegistry,
        max_iterations: int = 5,
    ):
        """
        初始化智能路由器

        初始化流程：
        1. 保存核心组件引用
        2. 创建AgentGraph实例
        3. 配置IntentDetector的LLM客户端
        4. 初始化用户行为分析器

        Args:
            llm: LLM客户端，用于生成回答和意图识别
            retriever: 深度融合检索器，用于知识库检索
            tool_registry: 工具注册表，用于Agent工具调用
            max_iterations: Agent最大迭代次数，默认5次
        """
        self._llm = llm
        self._retriever = retriever
        self._tool_registry = tool_registry
        self._agent_graph = AgentGraph(llm, tool_registry, max_iterations)
        IntentDetector.set_llm_client(llm)
        self._behavior_analyzer = None
        self._init_behavior_analyzer()

    def _init_behavior_analyzer(self) -> None:
        """
        初始化用户行为分析器

        行为分析器用于记录用户查询行为，包括：
        - 查询内容
        - 意图类型
        - 路由选择
        - 结果数量
        - 响应时间

        这些数据可用于后续分析和优化。
        """
        try:
            from app.core.user_behavior_analyzer import UserBehaviorAnalyzer
            self._behavior_analyzer = UserBehaviorAnalyzer()
        except Exception as e:
            logger.warning("Failed to init UserBehaviorAnalyzer: %s", str(e))
            self._behavior_analyzer = None

    def _record_behavior(self, user_id: str, query: str, intent: str, kb_id: str = "", result_count: int = 0, duration_ms: int = 0) -> None:
        """
        记录用户查询行为

        Args:
            user_id: 用户ID
            query: 查询内容
            intent: 意图类型
            kb_id: 知识库ID
            result_count: 结果数量
            duration_ms: 响应时间（毫秒）
        """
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
        knowledge_base_id: Optional[Union[str, List[str]]] = None,
        document_ids: Optional[List[str]] = None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        has_files: bool = False,
        file_contexts: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """
        同步路由入口 - 根据意图识别结果路由到不同处理路径

        处理流程：
        1. 上下文感知查询改写（利用对话历史）
        2. 意图识别（IntentDetector）
        3. 根据意图路由到RAG/Agent/Chitchat路径
        4. 记录用户行为

        路由决策逻辑：
        - KNOWLEDGE_QA: 知识库检索 + LLM生成
        - TOOL_CALL: Agent工具调用
        - CHITCHAT: 直接LLM回复
        - UNKNOWN: 默认走RAG路径

        Args:
            query: 用户查询
            knowledge_base_id: 知识库ID，支持单个字符串或字符串列表
            document_ids: 指定文档ID列表
            user_id: 用户ID
            session_id: 会话ID
            has_files: 是否包含文件上下文
            file_contexts: 文件上下文列表

        Returns:
            包含response、sources、route_type等信息的字典
        """
        from app.core.tracing import Span

        # 解析query中的知识库标记，提取标记映射关系
        parse_result = self._parse_kb_tags(query)
        cleaned_query = parse_result["cleaned_query"]
        kb_tags = parse_result["kb_tags"]

        # 判断是否为多知识库查询场景
        is_multi_kb = self._is_multi_kb_query(knowledge_base_id, kb_tags)

        with Span("smart_router.route", attributes={"query_length": len(cleaned_query), "has_kb": knowledge_base_id is not None, "is_multi_kb": is_multi_kb}):
            rewritten_query = self._rewrite_query_with_context(cleaned_query, session_id)
            effective_query = rewritten_query or cleaned_query
            is_follow_up = rewritten_query is not None
            # 多知识库场景下，使用第一个kb_id做意图检测（仅用于判断路由方向）
            primary_kb_id = self._get_primary_kb_id(knowledge_base_id)
            intent, intent_info = IntentDetector.detect(effective_query, has_files=has_files, knowledge_base_id=primary_kb_id)
            logger.info("SmartRouter: query='%s' rewritten='%s' is_follow_up=%s is_multi_kb=%s -> intent=%s, info=%s", query[:50], effective_query[:50] if rewritten_query else "N/A", is_follow_up, is_multi_kb, intent.value, intent_info)

            self._record_behavior(
                user_id=user_id or "", query=effective_query,
                intent=intent.value, kb_id=primary_kb_id or "",
            )

            if intent == IntentType.KNOWLEDGE_QA:
                if is_multi_kb:
                    return self._handle_rag_query_multi_kb(effective_query, knowledge_base_id, kb_tags, user_id, session_id, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info)
                return self._handle_rag_query(effective_query, primary_kb_id, user_id, session_id, document_ids=document_ids, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info, is_follow_up=is_follow_up)
            elif intent == IntentType.TOOL_CALL:
                return self._handle_agent_query(effective_query, primary_kb_id, user_id, session_id, intent_info=intent_info)
            elif intent == IntentType.CHITCHAT:
                return self._handle_chitchat(effective_query, user_id, session_id)
            else:
                if is_multi_kb:
                    return self._handle_rag_query_multi_kb(effective_query, knowledge_base_id, kb_tags, user_id, session_id, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info)
                return self._handle_rag_query(effective_query, primary_kb_id, user_id, session_id, document_ids=document_ids, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info, is_follow_up=is_follow_up)

    def route_stream(
        self,
        query: str,
        knowledge_base_id: Optional[Union[str, List[str]]] = None,
        document_ids: Optional[List[str]] = None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        has_files: bool = False,
        file_contexts: Optional[List[Dict]] = None,
    ) -> Generator[Dict[str, Any], None, None]:
        """
        流式路由入口 - 根据意图识别结果路由到不同处理路径，以SSE事件流返回

        与route()的区别：通过Generator逐步推送处理过程事件，
        前端可实时展示路由决策、检索结果、流式回答等。

        SSE事件类型：
        - route: 路由决策信息
        - sources: 检索结果
        - content: 流式文本片段
        - done: 生成完成
        - error: 错误信息

        Args:
            同route()方法

        Yields:
            SSE事件字典，包含type和data字段
        """
        try:
            # 解析query中的知识库标记，提取标记映射关系
            parse_result = self._parse_kb_tags(query)
            cleaned_query = parse_result["cleaned_query"]
            kb_tags = parse_result["kb_tags"]

            # 判断是否为多知识库查询场景
            is_multi_kb = self._is_multi_kb_query(knowledge_base_id, kb_tags)

            rewritten_query = self._rewrite_query_with_context(cleaned_query, session_id)
            effective_query = rewritten_query or cleaned_query
            is_follow_up = rewritten_query is not None
            # 多知识库场景下，使用第一个kb_id做意图检测（仅用于判断路由方向）
            primary_kb_id = self._get_primary_kb_id(knowledge_base_id)
            intent, intent_info = IntentDetector.detect(effective_query, has_files=has_files, knowledge_base_id=primary_kb_id)
            logger.info("SmartRouter stream: query='%s' rewritten='%s' is_follow_up=%s is_multi_kb=%s -> intent=%s, info=%s", query[:50], effective_query[:50] if rewritten_query else "N/A", is_follow_up, is_multi_kb, intent.value, intent_info)

            self._record_behavior(
                user_id=user_id or "", query=effective_query,
                intent=intent.value, kb_id=primary_kb_id or "",
            )

            yield {"type": "route", "data": {"intent": intent.value, "info": intent_info}}

            if intent == IntentType.KNOWLEDGE_QA:
                if is_multi_kb:
                    yield from self._handle_rag_query_stream_multi_kb(effective_query, knowledge_base_id, kb_tags, user_id, session_id, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info)
                else:
                    yield from self._handle_rag_query_stream(effective_query, primary_kb_id, user_id, session_id, document_ids=document_ids, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info, is_follow_up=is_follow_up)
            elif intent == IntentType.TOOL_CALL:
                yield from self._handle_agent_query_stream(effective_query, primary_kb_id, user_id, session_id, intent_info=intent_info)
            elif intent == IntentType.CHITCHAT:
                yield from self._handle_chitchat_stream(effective_query, user_id, session_id)
            else:
                if is_multi_kb:
                    yield from self._handle_rag_query_stream_multi_kb(effective_query, knowledge_base_id, kb_tags, user_id, session_id, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info)
                else:
                    yield from self._handle_rag_query_stream(effective_query, primary_kb_id, user_id, session_id, document_ids=document_ids, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info, is_follow_up=is_follow_up)
        except Exception as e:
            logger.error("SmartRouter stream error: %s", str(e), exc_info=True)
            yield {"type": "error", "data": {"message": f"处理过程中出现错误: {str(e)}"}}

    def _handle_rag_query(
        self, query: str, knowledge_base_id: Optional[str], user_id: Optional[str], session_id: Optional[str], document_ids: Optional[List[str]] = None, has_files: bool = False, file_contexts: Optional[List[Dict]] = None, intent_info: Optional[Dict] = None, is_follow_up: bool = False
    ) -> Dict[str, Any]:
        """
        处理RAG问答路径（同步版本）

        处理流程：
        1. 检查是否为知识库元数据查询（如"有几个文档"）
        2. 根据document_ids决定检索策略：
           - 有document_ids：直接加载指定文档的chunk
           - 无document_ids：从知识库检索或复用上一轮上下文
        3. 构建RAG提示词，调用LLM生成回答

        检索策略选择：
        - document_ids存在：直接加载，确保文档内容完整
        - 追问场景(is_follow_up=True)且上一轮是RAG：复用上下文
        - 默认：从知识库检索

        Args:
            query: 用户查询
            knowledge_base_id: 知识库ID
            user_id: 用户ID
            session_id: 会话ID
            document_ids: 指定文档ID列表
            has_files: 是否包含文件上下文
            file_contexts: 文件上下文列表
            intent_info: 意图识别附加信息
            is_follow_up: 是否为追问场景，仅在追问时复用上一轮上下文

        Returns:
            包含response、sources、route_type等的字典
        """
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
        elif is_follow_up:
            # 仅在追问场景下复用上一轮RAG上下文，避免不同问题返回相同检索结果
            prev_context = self._get_previous_rag_context(session_id, knowledge_base_id)
            if prev_context:
                context = prev_context["context"]
                sources = prev_context["sources"]
            else:
                context, sources, has_degradation = self._retrieve_from_knowledge_base(
                    query, knowledge_base_id, user_id, has_files,
                )
        else:
            context, sources, has_degradation = self._retrieve_from_knowledge_base(
                query, knowledge_base_id, user_id, has_files,
            )

        file_context_str = self._build_file_context(file_contexts)

        if not sources and not file_context_str:
            if knowledge_base_id:
                no_result_msg = (
                    "抱歉，在当前知识库中未检索到与您问题相关的内容。"
                    "可能的原因：\n"
                    "1. 知识库中尚未上传相关文档\n"
                    "2. 文档尚未完成索引处理\n"
                    "3. 向量存储服务异常，请联系管理员检查\n\n"
                    "建议：请确认知识库中是否有相关文档，或尝试换一种方式提问。"
                )
            else:
                no_result_msg = (
                    "抱歉，未找到与您问题相关的参考资料。"
                    "建议：请选择一个知识库后再提问，或尝试换一种方式提问。"
                )
            logger.warning("RAG query: no sources and no file context for query='%s', kb_id=%s", query[:50], knowledge_base_id)
            return {
                "response": no_result_msg,
                "route_type": "rag",
                "sources": [],
                "context": "",
                "token_count": 0,
                "trace_id": get_trace_id(),
            }

        prompt = self._build_rag_prompt(query, context, file_context_str, has_degradation=has_degradation, knowledge_base_id=knowledge_base_id)
        messages = self._build_rag_messages(prompt)
        try:
            result = self._llm.chat(messages, temperature=0.3)
        except Exception as e:
            logger.error("RAG LLM generation failed: %s", str(e), exc_info=True)
            return {
                "response": "抱歉，生成回答时出现错误，请稍后重试。",
                "route_type": "rag",
                "sources": sources,
                "context": context,
                "token_count": 0,
                "trace_id": get_trace_id(),
            }

        return {
            "response": result.get("content", ""),
            "route_type": "rag",
            "sources": sources,
            "context": context,
            "token_count": result.get("total_tokens", 0),
            "trace_id": get_trace_id(),
        }

    def _handle_rag_query_stream(
        self, query: str, knowledge_base_id: Optional[str], user_id: Optional[str], session_id: Optional[str], document_ids: Optional[List[str]] = None, has_files: bool = False, file_contexts: Optional[List[Dict]] = None, intent_info: Optional[Dict] = None, is_follow_up: bool = False
    ) -> Generator[Dict[str, Any], None, None]:
        """
        处理RAG问答路径（流式版本）

        与_handle_rag_query逻辑相同，但通过Generator逐步推送处理过程事件，
        前端可实时展示检索结果和流式回答。

        SSE事件顺序：
        1. sources: 检索结果
        2. content: 流式文本片段（多次）
        3. done: 生成完成

        Args:
            query: 用户查询
            knowledge_base_id: 知识库ID
            user_id: 用户ID
            session_id: 会话ID
            document_ids: 指定文档ID列表
            has_files: 是否包含文件上下文
            file_contexts: 文件上下文列表
            intent_info: 意图识别附加信息
            is_follow_up: 是否为追问场景，仅在追问时复用上一轮上下文

        Yields:
            SSE事件字典，包含type和data字段
        """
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
        elif is_follow_up:
            # 仅在追问场景下复用上一轮RAG上下文，避免不同问题返回相同检索结果
            prev_context = self._get_previous_rag_context(session_id, knowledge_base_id)
            if prev_context:
                context = prev_context["context"]
                sources = prev_context["sources"]
                yield {"type": "sources", "data": sources}
            else:
                context, sources, has_degradation = self._retrieve_from_knowledge_base(
                    query, knowledge_base_id, user_id, has_files,
                )
                yield {"type": "sources", "data": sources}
        else:
            context, sources, has_degradation = self._retrieve_from_knowledge_base(
                query, knowledge_base_id, user_id, has_files,
            )
            yield {"type": "sources", "data": sources}

        file_context_str = self._build_file_context(file_contexts)

        if not sources and not file_context_str:
            if knowledge_base_id:
                no_result_msg = (
                    "抱歉，在当前知识库中未检索到与您问题相关的内容。"
                    "可能的原因：\n"
                    "1. 知识库中尚未上传相关文档\n"
                    "2. 文档尚未完成索引处理\n"
                    "3. 向量存储服务异常，请联系管理员检查\n\n"
                    "建议：请确认知识库中是否有相关文档，或尝试换一种方式提问。"
                )
            else:
                no_result_msg = (
                    "抱歉，未找到与您问题相关的参考资料。"
                    "建议：请选择一个知识库后再提问，或尝试换一种方式提问。"
                )
            logger.warning("RAG stream: no sources and no file context for query='%s', kb_id=%s", query[:50], knowledge_base_id)
            yield {"type": "content", "data": {"text": no_result_msg}}
            yield {"type": "done", "data": {"response": no_result_msg, "route_type": "rag", "sources": [], "context": ""}}
            return

        prompt = self._build_rag_prompt(query, context, file_context_str, has_degradation=has_degradation, knowledge_base_id=knowledge_base_id)
        messages = self._build_rag_messages(prompt)

        full_response = ""
        try:
            for chunk in self._llm.chat_stream(messages, temperature=0.3):
                full_response += chunk
                yield {"type": "content", "data": {"text": chunk}}
        except Exception as e:
            logger.error("RAG stream generation failed: %s", str(e))
            if not full_response:
                full_response = "抱歉，生成回答时出现错误，请稍后重试。"
                yield {"type": "content", "data": {"text": full_response}}

        yield {"type": "done", "data": {"response": full_response, "route_type": "rag", "sources": sources, "context": context}}

    def _handle_kb_metadata_query(
        self, query: str, knowledge_base_id: str,
    ) -> Optional[Dict[str, Any]]:
        """
        处理知识库元数据查询（如'有几个文档'、'有哪些文档'等）

        直接从数据库查询知识库的文档列表，构造上下文给LLM，
        返回文档级sources而非chunk级。

        处理流程：
        1. 查询知识库基本信息
        2. 查询知识库下的所有文档
        3. 构建知识库信息上下文
        4. 调用LLM生成回答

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
            pm = get_prompt_manager()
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

            # 构建sources（在LLM调用之前，确保降级时也可使用）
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

            messages = [{"role": "user", "content": prompt}]
            try:
                result = self._llm.chat(messages, temperature=0.3)
            except Exception as e:
                logger.error("KB metadata LLM generation failed: %s", str(e))
                return {
                    "response": f"知识库 '{kb.name}' 共有 {len(documents)} 个文档，{kb.total_chunks} 个分块。",
                    "route_type": "rag",
                    "sources": sources,
                    "token_count": 0,
                    "trace_id": get_trace_id(),
                }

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

        Yields:
            SSE事件字典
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

            prompt = None
            pm = get_prompt_manager()
            if pm:
                try:
                    prompt = pm.render(
                        "rag.kb_metadata_query",
                        {"kb_info": kb_info, "query": query},
                    )
                except Exception as e:
                    logger.warning("PromptManager render failed for kb_metadata_query_stream: %s", str(e))
            if not prompt:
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
        """
        处理Agent工具调用路径（同步版本）

        调用AgentGraph执行ReAct推理流程，自动选择和调用工具，
        返回工具执行结果和LLM生成的最终回答。

        ReAct流程：
        1. Thought: 分析用户问题
        2. Plan: 制定执行计划
        3. Act: 选择并调用工具
        4. Observe: 观察工具返回结果
        5. 循环直到得到最终答案

        Args:
            query: 用户查询
            knowledge_base_id: 知识库ID
            user_id: 用户ID
            session_id: 会话ID
            intent_info: 意图识别附加信息

        Returns:
            包含response、route_type、tool_calls等的字典
        """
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
        """
        处理Agent工具调用路径（流式版本）

        调用AgentGraph执行ReAct推理流程，以流式方式推送推理过程事件，
        包括thought、plan、act、observe、tool_result、respond等。

        SSE事件类型：
        - thought: 思考过程
        - plan: 执行计划
        - act: 工具调用动作
        - observe: 观察结果
        - tool_result: 工具返回结果
        - respond: 最终回答

        Yields:
            SSE事件字典，包含type和data字段
        """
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
        """
        处理闲聊路径（同步版本）

        构建包含会话历史的消息列表，调用LLM生成友好回复。
        适用于问候、感谢、闲聊等非知识性问题。

        闲聊特点：
        - 不需要知识库检索
        - 支持上下文理解
        - 回复更自然、更友好

        Args:
            query: 用户查询
            user_id: 用户ID
            session_id: 会话ID

        Returns:
            包含response、route_type的字典
        """
        messages = self._build_chitchat_messages(query, session_id)
        try:
            result = self._llm.chat(messages, temperature=0.9)
        except Exception as e:
            logger.error("Chitchat LLM generation failed: %s", str(e), exc_info=True)
            return {
                "response": "抱歉，系统暂时无法回复，请稍后重试。",
                "route_type": "chitchat",
                "sources": [],
                "token_count": 0,
                "trace_id": get_trace_id(),
            }
        return {
            "route_type": "chitchat",
            "sources": [],
            "token_count": result.get("total_tokens", 0),
            "trace_id": get_trace_id(),
            "response": result.get("content", ""),
        }

    def _handle_chitchat_stream(
        self, query: str, user_id: Optional[str], session_id: Optional[str]
    ) -> Generator[Dict[str, Any], None, None]:
        """
        处理闲聊路径（流式版本）

        与_handle_chitchat逻辑相同，但以流式方式输出回复。

        Yields:
            SSE事件字典，包含type和data字段
        """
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

        消息结构：
        1. 系统消息：定义助手角色和当前日期
        2. 历史消息：最近几轮对话（如果有session_id）
        3. 用户消息：当前查询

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
        pm = get_prompt_manager()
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

        检索流程：
        1. 解析知识库ID列表
        2. 对每个知识库执行检索
        3. 合并并排序结果
        4. 过滤降级标记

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
                    logger.info("Retrieved %d results from kb_id=%s for query='%s'", len(results), kb_id, query[:50])
                    all_results.extend(results)
                has_degradation, all_results = self._filter_degradation_marker(all_results)
                # 过滤乱码内容并降权，避免乱码chunk占满检索位置
                all_results = self._filter_garbled_content(all_results)
                all_results.sort(key=lambda x: x.get("score", 0), reverse=True)
                sources = all_results[:10]
                # 对检索结果进行内容质量检测，标记加密残留和乱码
                sources = self._detect_sources_quality(sources)
                # 检索质量门控：检测检索结果与查询的相关性
                # 如果检索结果与查询完全不相关，清空结果避免LLM基于不相关内容生成幻觉答案
                sources = self._filter_irrelevant_sources(query, sources)
                context = "\n\n".join(
                    f"[来源{i+1}] {r.get('content', '')}" for i, r in enumerate(sources)
                )
            except Exception as e:
                logger.error("RAG retrieval failed: %s", str(e), exc_info=True)
                # 检索异常时设置降级标记，告知LLM检索结果可能不充分
                has_degradation = True

        return context, sources, has_degradation

    def _load_document_chunks_directly(self, document_ids: List[str]) -> Optional[Dict[str, Any]]:
        """
        直接加载指定文档的全部chunk内容

        当用户明确指定了文档时，跳过检索流程，直接从向量存储中
        按ID获取该文档的所有chunk，确保文档内容完整传递给LLM。

        处理流程：
        1. 从ChunkRegistry查询文档的所有chunk
        2. 获取chunk对应的vector_id
        3. 从VectorStore按ID获取内容
        4. 按chunk_index排序并构建上下文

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

            # 对从向量库直接加载的内容进行解密（与检索路径保持一致）
            kb_id = chunks[0].knowledge_base_id
            decrypted_contents = self._decrypt_loaded_contents(doc_contents, kb_id)

            sources = []
            context_parts = []
            for i, doc_data in enumerate(decrypted_contents):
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

            # 对直接加载的结果进行内容质量检测
            sources = self._detect_sources_quality(sources)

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

    def _decrypt_loaded_contents(
        self, doc_contents: List[Dict[str, Any]], kb_id: str
    ) -> List[Dict[str, Any]]:
        """
        对从向量库直接加载的内容进行解密

        当启用加密时，向量库中存储的是加密内容，直接加载的文档chunk
        需要经过解密才能用于LLM生成和前端展示。该方法与检索路径中的
        _decrypt_results保持一致的解密逻辑。

        Args:
            doc_contents: 从向量库加载的文档内容列表
            kb_id: 知识库ID，用作解密密钥的派生参数

        Returns:
            解密后的文档内容列表
        """
        encryption_service = getattr(self._retriever, '_encryption_service', None)
        if not encryption_service or not doc_contents:
            return doc_contents

        decrypted = []
        for doc_data in doc_contents:
            item = dict(doc_data)
            content = item.get("content", "")
            if content:
                try:
                    item["content"] = encryption_service.decrypt_text(content, kb_id=kb_id)
                except Exception as e:
                    logger.warning("Direct load content decryption failed: %s", str(e))
            decrypted.append(item)
        return decrypted

    def _filter_irrelevant_sources(
        self,
        query: str,
        sources: List[Dict[str, Any]],
        min_relevant_count: int = 1,
        relevance_score_threshold: float = 0.3,
    ) -> List[Dict[str, Any]]:
        """
        检索质量门控 - 过滤与查询不相关的检索结果

        当检索结果与查询完全不相关时，如果仍传递给LLM，
        LLM会基于不相关内容生成幻觉答案或自由发挥。
        此方法通过Embedding相似度检测相关性，过滤掉不相关结果。

        判定逻辑：
        1. 计算查询与每个检索结果的语义相似度
        2. 统计相似度超过阈值的结果数量
        3. 如果相关结果数量不足，清空所有结果（避免LLM基于不相关内容生成答案）

        Args:
            query: 用户查询
            sources: 检索结果列表
            min_relevant_count: 最少相关结果数量，低于此值清空结果
            relevance_score_threshold: 相关性分数阈值

        Returns:
            过滤后的检索结果（可能为空列表）
        """
        if not sources:
            return sources

        if not query or len(query.strip()) < 2:
            return sources

        try:
            from app.core.embedding_manager import EmbeddingManager
            embedding_mgr = EmbeddingManager.get_instance()
            if embedding_mgr is None:
                return sources

            query_embedding = embedding_mgr.get_embedding(query[:300])
            if query_embedding is None:
                return sources

            relevant_count = 0
            for source in sources:
                content = source.get("content", "")
                if not content or len(content.strip()) < 10:
                    continue
                content_embedding = embedding_mgr.get_embedding(content[:300])
                if content_embedding is None:
                    continue

                from app.utils.helpers import cosine_similarity
                sim = cosine_similarity(query_embedding, content_embedding)
                source["_query_similarity"] = round(sim, 4)

                if sim >= relevance_score_threshold:
                    relevant_count += 1

            if relevant_count < min_relevant_count:
                logger.warning(
                    "Retrieval quality gate: only %d/%d sources relevant (threshold=%.2f) for query='%s', clearing all sources",
                    relevant_count, len(sources), relevance_score_threshold, query[:50],
                )
                return []

            logger.debug(
                "Retrieval quality gate: %d/%d sources relevant for query='%s'",
                relevant_count, len(sources), query[:50],
            )
            return sources

        except Exception as e:
            logger.warning("Retrieval quality gate check failed, keeping sources: %s", str(e))
            return sources

    def _detect_sources_quality(self, sources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        对检索结果进行内容质量检测

        检测加密残留和PDF乱码等异常内容，在metadata中添加
        content_quality标记，供前端展示友好提示。

        Args:
            sources: 检索结果列表

        Returns:
            添加了质量标签的检索结果列表
        """
        try:
            from app.core.content_quality_detector import ContentQualityDetector
            return ContentQualityDetector.detect_sources_quality(sources)
        except Exception as e:
            logger.warning("Content quality detection failed: %s", str(e))
            return sources

    def _rewrite_query_with_context(self, query: str, session_id: Optional[str]) -> Optional[str]:
        """
        基于会话历史的上下文感知查询改写

        当用户输入简短追问（如"今天呢？"、"还有吗"、"详细说说"）时，
        利用会话历史将追问改写为完整问题，使意图检测和后续处理更准确。

        改写策略：
        1. 快速判断：查询长度<=15且包含追问指示词时触发改写
        2. 意图延续：上一轮是TOOL_CALL时，追问大概率延续相同意图
        3. LLM改写：将最近2轮对话历史+当前查询交给LLM，生成完整问题

        追问指示词：
        - 疑问词：呢、吗、吧
        - 延续词：还有、也、再、那、然后
        - 动作词：接着、继续、详细、具体、更多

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

        从数据库查询指定会话的最近消息，用于：
        - 上下文感知查询改写
        - 闲聊消息构建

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

        Prompt设计：
        1. 提供对话历史作为上下文
        2. 提供当前日期用于相对日期转换
        3. 明确改写要求（补全信息、保持意图、简洁输出）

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

    def _get_previous_rag_context(self, session_id: Optional[str], knowledge_base_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        获取上一轮RAG对话的上下文，用于追问场景复用

        当用户在对话中追问（如"给我个摘要"、"详细说说"等），
        从数据库中查询上一轮assistant消息的sources，
        重建context传递给LLM，避免重新检索导致结果不一致。

        复用条件：
        - 上一轮为RAG类型的assistant消息
        - 当前请求的knowledge_base_id与上一轮所属会话的knowledge_base_id一致
          （避免切换知识库后仍然复用旧知识库的上下文）

        复用场景：
        - 追问要求总结
        - 追问要求详细解释
        - 追问要求提取特定信息

        Args:
            session_id: 会话ID
            knowledge_base_id: 当前请求的知识库ID，用于校验是否与上一轮一致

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

            # 校验当前请求的knowledge_base_id与上一轮所属会话的knowledge_base_id是否一致
            # 如果不一致，说明用户切换了知识库，不应复用旧上下文
            if knowledge_base_id:
                try:
                    from app import db
                    from app.models.chat import ChatSession
                    session = db.session.get(ChatSession, session_id)
                    if session and session.knowledge_base_id != knowledge_base_id:
                        logger.info(
                            "Previous RAG context skipped: kb mismatch, current=%s, session=%s",
                            knowledge_base_id, session.knowledge_base_id,
                        )
                        return None
                except Exception as e:
                    logger.warning("Failed to check session knowledge_base_id: %s", str(e))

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
        """
        构建文件上下文字符串

        将用户上传的文件内容格式化为可传递给LLM的上下文字符串。

        格式：
        【文件: 文件名】
        文件内容...

        Args:
            file_contexts: 文件上下文列表，每项包含filename和content

        Returns:
            格式化后的文件上下文字符串
        """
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

        降级标记类型：
        - id为"degradation_marker"
        - metadata.type为"system_degradation"

        Args:
            results: 检索结果列表

        Returns:
            (has_degradation, filtered_results) 元组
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
    def _filter_garbled_content(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        过滤乱码内容并降权

        检索结果中可能包含乱码chunk（PDF解析错误、编码问题等），
        这些chunk对LLM生成答案没有价值，且会浪费上下文窗口。
        处理策略：
        1. 对content_quality为garbled的chunk大幅降权（分数乘以0.3）
        2. 如果降权后仍有足够数量的非乱码结果，则过滤掉乱码chunk
        3. 如果非乱码结果不足，保留部分乱码chunk避免结果为空

        Args:
            results: 检索结果列表

        Returns:
            过滤/降权后的结果列表
        """
        if not results:
            return results

        # 分离乱码和非乱码结果
        normal_results = []
        garbled_results = []
        for r in results:
            content_quality = r.get("metadata", {}).get("content_quality", {})
            # 兼容dict和str类型的content_quality
            if isinstance(content_quality, dict):
                quality = content_quality.get("quality", "normal")
            else:
                quality = str(content_quality)
            if quality == "garbled":
                # 乱码内容降权
                r["score"] = r.get("score", 0) * 0.3
                garbled_results.append(r)
            else:
                normal_results.append(r)

        # 如果非乱码结果足够（>=5），只保留非乱码结果
        if len(normal_results) >= 5:
            return normal_results

        # 非乱码结果不足，保留部分乱码结果补充（最多补充3个）
        supplement_count = min(3, len(garbled_results))
        return normal_results + garbled_results[:supplement_count]

    @staticmethod
    def _clean_kb_tag_prefix(query: str) -> str:
        """
        清理查询中的知识库标记前缀

        前端UI在用户选择知识库时会在查询前添加标记，如：
        - 【#迪士尼文档】 迪士尼有哪些适合儿童玩的
        - 【#技术手册】 如何安装

        这些标记仅用于前端路由，不属于用户实际查询内容。
        如果不去除，会严重影响：
        1. 向量检索：标记文本会被embedding，导致语义偏移
        2. BM25检索：标记中的关键词会参与匹配，干扰精确度
        3. 查询改写：HyDE会基于标记内容生成假设性文档

        Args:
            query: 原始查询文本

        Returns:
            清理标记后的查询文本
        """
        import re
        # 匹配【#xxx】格式的知识库标记，允许可选的空格
        cleaned = re.sub(r'【#[^】]*】\s*', '', query)
        return cleaned.strip() if cleaned.strip() else query

    @staticmethod
    def _build_rag_prompt(query: str, context: str, file_context: str = "", has_degradation: bool = False, knowledge_base_id: Optional[str] = None) -> str:
        """
        构建RAG提示词

        根据检索结果和文件上下文构建完整的RAG提示词，
        支持降级模式（当检索相关性不足时提示LLM避免幻觉）。

        提示词结构：
        1. 文件上下文（如果有）
        2. 知识库检索结果（如果有）
        3. 用户问题
        4. 回答要求

        降级模式：
        - 明确告知检索结果相关性较低
        - 要求LLM避免编造答案
        - 允许基于通用知识回答但需标注

        Args:
            query: 用户查询
            context: 知识库检索结果上下文
            file_context: 文件上下文
            has_degradation: 是否处于降级模式
            knowledge_base_id: 知识库ID，用于区分是否选了知识库

        Returns:
            构建好的提示词字符串
        """
        sections = []

        if file_context:
            sections.append(f"用户上传的文件内容：\n{file_context}")

        if context:
            sections.append(f"知识库检索结果：\n{context}")

        pm = get_prompt_manager()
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
                    if knowledge_base_id:
                        return pm.render(
                            "rag.answer_generation",
                            {"query": query},
                            variant="degradation_no_context",
                        )
                    return pm.render(
                        "rag.answer_generation",
                        {"query": query},
                        variant="no_kb_no_context",
                    )
                if sections:
                    ref_text = "\n\n".join(sections)
                    return pm.render(
                        "rag.answer_generation",
                        {"ref_text": ref_text, "query": query},
                    )
                if knowledge_base_id:
                    return pm.render(
                        "rag.answer_generation",
                        {"query": query},
                        variant="kb_no_context",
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
                    f"提示：当前检索结果与您问题的相关性可能不够充分，但其中可能包含部分有价值的信息。请按以下原则回答：\n"
                    f"1. 优先从参考资料中提取与问题相关的内容进行回答，并标注来源编号（如[来源1]）\n"
                    f"2. 如果参考资料中的信息不足以完整回答问题，请明确说明哪些部分来自检索结果，哪些部分是基于通用知识的补充\n"
                    f"3. 不要编造参考资料中不存在的信息\n\n"
                    f"---参考资料开始---\n"
                    f"{ref_text}\n"
                    f"---参考资料结束---\n\n"
                    f"用户问题：{query}\n\n"
                    f"请给出诚实、准确的回答。回答总长度不应超过参考资料的总篇幅。"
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
                f"---参考资料开始---\n"
                f"{ref_text}\n"
                f"---参考资料结束---\n\n"
                f"用户问题：{query}\n\n"
                f"请给出准确、简洁的回答，并在适当位置引用来源编号（如[来源1]）或文件名。"
                f"注意：不要添加参考资料中不存在的信息，回答总长度不应超过参考资料的总篇幅。"
            )
        if knowledge_base_id:
            return (
                f"用户问题：{query}\n\n"
                f"当前知识库中未检索到与您问题相关的内容，请明确告知用户未找到相关信息，"
                f"不要基于通用知识编造答案。建议用户尝试换一种方式提问或检查知识库中的文档。"
            )
        return (
            f"用户问题：{query}\n\n"
            f"请根据你的知识回答。如果不确定，请明确说明。"
        )

    def _build_rag_messages(self, prompt: str) -> List[Dict[str, str]]:
        """
        构建RAG LLM消息列表，分离system和user角色

        通过PromptManager的render_system_user方法获取分离的system和user文本，
        构建包含system约束的消息列表。system消息中包含严格的grounding指令，
        确保LLM仅基于参考资料回答，不使用外部知识扩展内容。

        当PromptManager不可用或模板无system字段时，回退为纯user消息，
        并在user消息前添加硬编码的grounding约束。

        Args:
            prompt: _build_rag_prompt生成的完整提示词

        Returns:
            消息列表，格式为[{"role": "system", "content": ...}, {"role": "user", "content": ...}]
        """
        pm = get_prompt_manager()
        if pm:
            try:
                # 从prompt中提取query变量用于system prompt渲染
                # 不需要传入ref_text等变量，system prompt只包含角色约束规则
                system_text, _ = pm.render_system_user("rag.answer_generation", {})
                if system_text:
                    return [
                        {"role": "system", "content": system_text},
                        {"role": "user", "content": prompt},
                    ]
            except Exception as e:
                logger.warning("render_system_user failed, using hardcoded system prompt: %s", str(e))

        # 回退：在user消息前添加硬编码的grounding system指令
        system_prompt = (
            "你是一个严格基于参考资料回答问题的助手。你必须遵守以下规则：\n"
            "1. 你的回答必须完全基于提供的参考资料，不得添加参考资料中不存在的信息\n"
            "2. 不得使用你的参数知识或训练数据来补充回答\n"
            "3. 如果参考资料不足以完整回答，请明确说明，而不是自行补充\n"
            "4. 回答总长度不应超过参考资料的总篇幅\n"
            "5. 每一条陈述都必须能在参考资料中找到依据，并引用来源编号"
        )
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ]

    def _resolve_kb_ids(self, knowledge_base_id: Optional[str], user_id: Optional[str], has_files: bool) -> List[str]:
        """
        解析知识库ID列表

        根据参数决定检索哪些知识库：
        1. 如果指定了knowledge_base_id，直接使用
        2. 如果has_files=True但未指定kb_id，则使用用户的所有知识库

        这种设计支持：
        - 明确指定知识库检索
        - 文件上传场景自动选择用户知识库

        Args:
            knowledge_base_id: 指定的知识库ID
            user_id: 用户ID
            has_files: 是否包含文件上下文

        Returns:
            知识库ID列表
        """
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

    @staticmethod
    def _get_primary_kb_id(knowledge_base_id: Optional[Union[str, List[str]]] = None) -> Optional[str]:
        """
        从knowledge_base_id参数中提取主知识库ID

        多知识库场景下，部分组件（如意图检测）只需要一个kb_id，
        此方法提取第一个作为主知识库ID。

        Args:
            knowledge_base_id: 知识库ID，可能是字符串或字符串列表

        Returns:
            第一个知识库ID字符串，或None
        """
        if knowledge_base_id is None:
            return None
        if isinstance(knowledge_base_id, list):
            return knowledge_base_id[0] if knowledge_base_id else None
        return knowledge_base_id

    @staticmethod
    def _is_multi_kb_query(
        knowledge_base_id: Optional[Union[str, List[str]]] = None,
        kb_tags: Optional[List[Dict[str, str]]] = None,
    ) -> bool:
        """
        判断是否为多知识库查询场景

        满足以下任一条件即为多知识库查询：
        1. knowledge_base_id为列表且包含多个ID
        2. query中包含多个知识库标记（如【#迪士尼文档】【#保险】）

        Args:
            knowledge_base_id: 知识库ID参数
            kb_tags: 从query中解析出的知识库标记列表

        Returns:
            是否为多知识库查询
        """
        if isinstance(knowledge_base_id, list) and len(knowledge_base_id) > 1:
            return True
        if kb_tags and len(kb_tags) > 1:
            return True
        return False

    @staticmethod
    def _parse_kb_tags(query: str) -> Dict[str, Any]:
        """
        解析查询中的知识库标记，提取标记映射关系

        前端UI在用户选择知识库时会在查询中添加标记，如：
        - 【#迪士尼文档】 迪士尼有哪些适合儿童玩的
        - 【#技术手册】 如何安装

        此方法在原有_clean_kb_tag_prefix的基础上增强：
        1. 提取所有【#xxx】标记及其名称
        2. 清理query中的标记，得到干净的查询文本
        3. 返回标记列表和清理后的查询

        Args:
            query: 原始查询文本

        Returns:
            {
                "cleaned_query": 清理标记后的查询文本,
                "kb_tags": [{"name": "迪士尼文档"}, {"name": "保险"}]
            }
        """
        import re

        kb_tags = []
        # 匹配【#xxx】格式的知识库标记
        tag_pattern = re.compile(r'【#([^】]*)】\s*')
        matches = tag_pattern.finditer(query)

        for match in matches:
            kb_name = match.group(1).strip()
            if kb_name:
                kb_tags.append({"name": kb_name})

        # 清理query中的标记
        cleaned = tag_pattern.sub('', query)
        cleaned = cleaned.strip() if cleaned.strip() else query

        return {
            "cleaned_query": cleaned,
            "kb_tags": kb_tags,
        }

    def _resolve_kb_ids_from_tags(
        self,
        kb_tags: List[Dict[str, str]],
        knowledge_base_id: Optional[Union[str, List[str]]] = None,
    ) -> List[Dict[str, str]]:
        """
        根据知识库标记名称解析为知识库ID，并与前端传入的kb_id合并

        处理流程：
        1. 从kb_tags中提取知识库名称
        2. 查询数据库将名称映射为kb_id
        3. 与前端传入的knowledge_base_id合并去重

        Args:
            kb_tags: 从query中解析出的知识库标记列表
            knowledge_base_id: 前端传入的知识库ID

        Returns:
            [{"kb_id": "xxx", "kb_name": "迪士尼文档"}, ...] 列表
        """
        resolved = []
        seen_kb_ids = set()

        # 先处理前端传入的kb_id列表
        if knowledge_base_id:
            if isinstance(knowledge_base_id, list):
                for kb_id in knowledge_base_id:
                    if kb_id and kb_id not in seen_kb_ids:
                        seen_kb_ids.add(kb_id)
                        # 查询知识库名称
                        kb_name = self._get_kb_name_by_id(kb_id)
                        resolved.append({"kb_id": kb_id, "kb_name": kb_name or ""})
            elif isinstance(knowledge_base_id, str) and knowledge_base_id:
                if knowledge_base_id not in seen_kb_ids:
                    seen_kb_ids.add(knowledge_base_id)
                    kb_name = self._get_kb_name_by_id(knowledge_base_id)
                    resolved.append({"kb_id": knowledge_base_id, "kb_name": kb_name or ""})

        # 再处理query标记中的知识库名称
        for tag in kb_tags:
            kb_name = tag.get("name", "")
            if not kb_name:
                continue
            kb_id = self._get_kb_id_by_name(kb_name)
            if kb_id and kb_id not in seen_kb_ids:
                seen_kb_ids.add(kb_id)
                resolved.append({"kb_id": kb_id, "kb_name": kb_name})

        return resolved

    @staticmethod
    def _get_kb_name_by_id(kb_id: str) -> Optional[str]:
        """
        根据知识库ID查询知识库名称

        Args:
            kb_id: 知识库ID

        Returns:
            知识库名称，或None
        """
        try:
            from app import db
            from app.models.knowledge_base import KnowledgeBase
            kb = db.session.query(KnowledgeBase.name).filter(
                KnowledgeBase.id == kb_id,
            ).first()
            return kb.name if kb else None
        except Exception as e:
            logger.warning("Failed to get kb name by id: %s", str(e))
            return None

    @staticmethod
    def _get_kb_id_by_name(kb_name: str) -> Optional[str]:
        """
        根据知识库名称查询知识库ID

        Args:
            kb_name: 知识库名称

        Returns:
            知识库ID，或None
        """
        try:
            from app import db
            from app.models.knowledge_base import KnowledgeBase
            kb = db.session.query(KnowledgeBase.id).filter(
                KnowledgeBase.name == kb_name,
                KnowledgeBase.status == "active",
            ).first()
            return str(kb.id) if kb else None
        except Exception as e:
            logger.warning("Failed to get kb id by name: %s", str(e))
            return None

    def _decompose_multi_kb_query(
        self,
        query: str,
        kb_tags: List[Dict[str, str]],
        resolved_kbs: List[Dict[str, str]],
    ) -> List[Dict[str, Any]]:
        """
        拆解多知识库查询为子问题列表

        策略A（优先）：基于【#xxx】标记位置拆解
        当query中存在知识库标记时，按标记将query分段，
        每段对应一个知识库的子查询。

        策略B（兜底）：LLM拆解
        当query中没有标记但传入了多个kb_id时，
        让LLM将query拆解为多个子问题并分配到各知识库。

        Args:
            query: 清理标记后的查询文本
            kb_tags: 从原始query中解析出的知识库标记
            resolved_kbs: 已解析的知识库列表 [{"kb_id", "kb_name"}]

        Returns:
            [{"sub_query": "子问题", "kb_id": "知识库ID", "kb_name": "知识库名称"}]
        """
        # 策略A：基于标记位置拆解
        if kb_tags and len(kb_tags) == len(resolved_kbs):
            return self._decompose_by_tags(query, kb_tags, resolved_kbs)

        # 策略B：LLM拆解
        if resolved_kbs:
            return self._decompose_by_llm(query, resolved_kbs)

        return []

    def _decompose_by_tags(
        self,
        query: str,
        kb_tags: List[Dict[str, str]],
        resolved_kbs: List[Dict[str, str]],
    ) -> List[Dict[str, Any]]:
        """
        基于知识库标记位置拆解子问题

        将query按标记位置分段，每段关联到对应的知识库。
        如果无法有效分段，则将完整query作为每个知识库的子查询。

        Args:
            query: 清理标记后的查询文本
            kb_tags: 知识库标记列表
            resolved_kbs: 已解析的知识库列表

        Returns:
            子问题列表
        """
        import re

        # 重新解析原始query，获取每个标记后的文本段
        # 原始query格式示例："从【#迪士尼文档】中找出...，再从【#保险】找出..."
        # 清理后query格式："从中找出...，再从找出..."
        # 需要用标记位置来切分

        # 使用更精细的切分：在每个标记位置将query分为多段
        # 简化策略：如果标记数量与知识库数量一致，将完整query作为每个库的子查询
        # 但附加知识库名称作为检索增强
        sub_queries = []

        for i, resolved_kb in enumerate(resolved_kbs):
            kb_name = resolved_kb.get("kb_name", "")
            kb_id = resolved_kb.get("kb_id", "")

            # 构建子查询：在原始query基础上附加知识库名称作为检索增强
            sub_query = query
            if kb_name and kb_name not in query:
                sub_query = f"{kb_name} {query}"

            sub_queries.append({
                "sub_query": sub_query,
                "kb_id": kb_id,
                "kb_name": kb_name,
            })

        return sub_queries

    def _decompose_by_llm(
        self,
        query: str,
        resolved_kbs: List[Dict[str, str]],
    ) -> List[Dict[str, Any]]:
        """
        使用LLM拆解多知识库查询为子问题

        当query中没有明确的标记，但传入了多个知识库ID时，
        让LLM分析query并将子问题分配到各知识库。

        Args:
            query: 用户查询文本
            resolved_kbs: 已解析的知识库列表

        Returns:
            子问题列表
        """
        kb_list_str = "\n".join(
            f"- 知识库名称: {kb['kb_name']}, 知识库ID: {kb['kb_id']}"
            for kb in resolved_kbs
        )

        prompt = (
            f"请将以下用户查询拆解为多个子问题，每个子问题对应一个知识库。\n\n"
            f"用户查询: {query}\n\n"
            f"可用的知识库:\n{kb_list_str}\n\n"
            f"请返回JSON格式的结果，格式如下:\n"
            f'[{{"sub_query": "子问题内容", "kb_name": "对应的知识库名称"}}]\n\n'
            f"要求:\n"
            f"1. 每个子问题应该是一个独立的、完整的查询\n"
            f"2. 每个子问题必须对应一个可用的知识库\n"
            f"3. 只返回JSON，不要其他内容\n"
            f"4. 如果查询无法拆解，将完整查询分配给最相关的知识库\n"
        )

        try:
            messages = [{"role": "user", "content": prompt}]
            result = self._llm.chat(messages, temperature=0.1, max_tokens=500)
            content = result.get("content", "")

            # 解析JSON
            if "[" in content and "]" in content:
                json_str = content[content.index("["):content.rindex("]") + 1]
                parsed = json.loads(json_str)

                # 构建kb_name到kb_id的映射
                name_to_id = {kb["kb_name"]: kb["kb_id"] for kb in resolved_kbs}

                sub_queries = []
                for item in parsed:
                    kb_name = item.get("kb_name", "")
                    kb_id = name_to_id.get(kb_name, "")
                    if kb_id:
                        sub_queries.append({
                            "sub_query": item.get("sub_query", query),
                            "kb_id": kb_id,
                            "kb_name": kb_name,
                        })

                if sub_queries:
                    return sub_queries
        except Exception as e:
            logger.warning("LLM decompose multi-kb query failed: %s", str(e))

        # LLM拆解失败时，将完整query分配给每个知识库
        return [
            {
                "sub_query": query,
                "kb_id": kb["kb_id"],
                "kb_name": kb["kb_name"],
            }
            for kb in resolved_kbs
        ]

    def _handle_rag_query_multi_kb(
        self,
        query: str,
        knowledge_base_id: Optional[Union[str, List[str]]],
        kb_tags: List[Dict[str, str]],
        user_id: Optional[str],
        session_id: Optional[str],
        has_files: bool = False,
        file_contexts: Optional[List[Dict]] = None,
        intent_info: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """
        处理多知识库RAG问答路径（同步版本）

        处理流程：
        1. 解析知识库标记，映射为kb_id列表
        2. 拆解子问题
        3. 对每个子问题分别检索对应知识库
        4. 合并检索结果，标注来源知识库
        5. 构建整合Prompt，调用LLM生成统一摘要

        Args:
            query: 用户查询（已清理标记）
            knowledge_base_id: 知识库ID，可能是字符串或列表
            kb_tags: 从原始query中解析出的知识库标记
            user_id: 用户ID
            session_id: 会话ID
            has_files: 是否包含文件上下文
            file_contexts: 文件上下文列表
            intent_info: 意图识别附加信息

        Returns:
            包含response、sources、route_type等的字典
        """
        # 解析知识库ID
        resolved_kbs = self._resolve_kb_ids_from_tags(kb_tags, knowledge_base_id)

        if not resolved_kbs:
            logger.warning("Multi-kb query but no resolved knowledge bases, falling back to single kb")
            primary_kb_id = self._get_primary_kb_id(knowledge_base_id)
            return self._handle_rag_query(query, primary_kb_id, user_id, session_id, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info)

        # 拆解子问题
        sub_queries = self._decompose_multi_kb_query(query, kb_tags, resolved_kbs)

        if not sub_queries:
            logger.warning("Multi-kb query decomposition returned empty, using full query for all kbs")
            sub_queries = [
                {"sub_query": query, "kb_id": kb["kb_id"], "kb_name": kb["kb_name"]}
                for kb in resolved_kbs
            ]

        # 分别检索每个知识库
        all_sources = []
        all_context_parts = []
        has_degradation = False

        for sq in sub_queries:
            sub_query = sq["sub_query"]
            kb_id = sq["kb_id"]
            kb_name = sq["kb_name"]

            context, sources, degradation = self._retrieve_from_knowledge_base(
                sub_query, kb_id, user_id, has_files,
            )

            if degradation:
                has_degradation = True

            # 为检索结果标注来源知识库
            for source in sources:
                source["kb_name"] = kb_name
                source["kb_id"] = kb_id

            all_sources.extend(sources)

            if context:
                all_context_parts.append(f"【知识库: {kb_name}】\n{context}")

        # 合并上下文
        merged_context = "\n\n".join(all_context_parts)

        file_context_str = self._build_file_context(file_contexts)

        if not all_sources and not file_context_str:
            no_result_msg = (
                "抱歉，在指定的知识库中未检索到与您问题相关的内容。"
                "建议：请确认知识库中是否有相关文档，或尝试换一种方式提问。"
            )
            logger.warning("Multi-kb RAG query: no sources for query='%s'", query[:50])
            return {
                "response": no_result_msg,
                "route_type": "rag",
                "sources": [],
                "context": "",
                "token_count": 0,
                "trace_id": get_trace_id(),
            }

        # 构建多知识库整合Prompt
        prompt = self._build_multi_kb_rag_prompt(query, merged_context, file_context_str, has_degradation=has_degradation)
        messages = self._build_rag_messages(prompt)

        try:
            result = self._llm.chat(messages, temperature=0.3)
        except Exception as e:
            logger.error("Multi-kb RAG LLM generation failed: %s", str(e), exc_info=True)
            return {
                "response": "抱歉，生成回答时出现错误，请稍后重试。",
                "route_type": "rag",
                "sources": all_sources,
                "context": merged_context,
                "token_count": 0,
                "trace_id": get_trace_id(),
            }

        return {
            "response": result.get("content", ""),
            "route_type": "rag",
            "sources": all_sources,
            "context": merged_context,
            "token_count": result.get("total_tokens", 0),
            "trace_id": get_trace_id(),
        }

    def _handle_rag_query_stream_multi_kb(
        self,
        query: str,
        knowledge_base_id: Optional[Union[str, List[str]]],
        kb_tags: List[Dict[str, str]],
        user_id: Optional[str],
        session_id: Optional[str],
        has_files: bool = False,
        file_contexts: Optional[List[Dict]] = None,
        intent_info: Optional[Dict] = None,
    ) -> Generator[Dict[str, Any], None, None]:
        """
        处理多知识库RAG问答路径（流式版本）

        与_handle_rag_query_multi_kb逻辑相同，但以流式方式输出回复。

        SSE事件顺序：
        1. sources: 各知识库的检索结果
        2. content: 流式文本片段（多次）
        3. done: 生成完成

        Args:
            同_handle_rag_query_multi_kb

        Yields:
            SSE事件字典
        """
        # 解析知识库ID
        resolved_kbs = self._resolve_kb_ids_from_tags(kb_tags, knowledge_base_id)

        if not resolved_kbs:
            logger.warning("Multi-kb stream query but no resolved knowledge bases, falling back to single kb")
            primary_kb_id = self._get_primary_kb_id(knowledge_base_id)
            yield from self._handle_rag_query_stream(query, primary_kb_id, user_id, session_id, has_files=has_files, file_contexts=file_contexts, intent_info=intent_info)
            return

        # 拆解子问题
        sub_queries = self._decompose_multi_kb_query(query, kb_tags, resolved_kbs)

        if not sub_queries:
            sub_queries = [
                {"sub_query": query, "kb_id": kb["kb_id"], "kb_name": kb["kb_name"]}
                for kb in resolved_kbs
            ]

        # 分别检索每个知识库
        all_sources = []
        all_context_parts = []
        has_degradation = False

        for sq in sub_queries:
            sub_query = sq["sub_query"]
            kb_id = sq["kb_id"]
            kb_name = sq["kb_name"]

            context, sources, degradation = self._retrieve_from_knowledge_base(
                sub_query, kb_id, user_id, has_files,
            )

            if degradation:
                has_degradation = True

            for source in sources:
                source["kb_name"] = kb_name
                source["kb_id"] = kb_id

            all_sources.extend(sources)

            if context:
                all_context_parts.append(f"【知识库: {kb_name}】\n{context}")

        # 推送检索结果
        yield {"type": "sources", "data": all_sources}

        # 合并上下文
        merged_context = "\n\n".join(all_context_parts)
        file_context_str = self._build_file_context(file_contexts)

        if not all_sources and not file_context_str:
            no_result_msg = (
                "抱歉，在指定的知识库中未检索到与您问题相关的内容。"
                "建议：请确认知识库中是否有相关文档，或尝试换一种方式提问。"
            )
            logger.warning("Multi-kb RAG stream: no sources for query='%s'", query[:50])
            yield {"type": "content", "data": {"text": no_result_msg}}
            yield {"type": "done", "data": {"response": no_result_msg, "route_type": "rag", "sources": [], "context": ""}}
            return

        # 构建多知识库整合Prompt
        prompt = self._build_multi_kb_rag_prompt(query, merged_context, file_context_str, has_degradation=has_degradation)
        messages = self._build_rag_messages(prompt)

        full_response = ""
        try:
            for chunk in self._llm.chat_stream(messages, temperature=0.3):
                full_response += chunk
                yield {"type": "content", "data": {"text": chunk}}
        except Exception as e:
            logger.error("Multi-kb RAG stream generation failed: %s", str(e))
            if not full_response:
                full_response = "抱歉，生成回答时出现错误，请稍后重试。"
                yield {"type": "content", "data": {"text": full_response}}

        yield {"type": "done", "data": {"response": full_response, "route_type": "rag", "sources": all_sources, "context": merged_context}}

    @staticmethod
    def _build_multi_kb_rag_prompt(
        query: str,
        context: str,
        file_context: str = "",
        has_degradation: bool = False,
    ) -> str:
        """
        构建多知识库整合RAG提示词

        与_build_rag_prompt的区别：
        - 明确告知LLM检索结果来自不同知识库
        - 要求LLM整合不同来源的信息生成统一摘要
        - 要求标注每条信息的来源知识库

        Args:
            query: 用户查询
            context: 合并后的多知识库检索结果上下文
            file_context: 文件上下文
            has_degradation: 是否处于降级模式

        Returns:
            构建好的提示词字符串
        """
        sections = []

        if file_context:
            sections.append(f"用户上传的文件内容:\n{file_context}")

        if context:
            sections.append(
                f"以下是从多个知识库中检索到的参考资料（已标注来源知识库）:\n{context}"
            )

        ref_text = "\n\n".join(sections)

        if has_degradation:
            if sections:
                return (
                    f"请基于以下参考资料回答用户问题。注意：部分检索结果相关性可能较低，"
                    f"请谨慎参考，不要编造参考资料中不存在的信息。\n\n"
                    f"---参考资料开始---\n"
                    f"{ref_text}\n"
                    f"---参考资料结束---\n\n"
                    f"用户问题: {query}\n\n"
                    f"要求:\n"
                    f"1. 分别从各知识库中提取相关信息\n"
                    f"2. 整合成一份连贯的摘要回答\n"
                    f"3. 标注每条信息的来源知识库名称\n"
                    f"4. 如果某个知识库中没有相关信息，请明确说明\n"
                    f"5. 不要添加参考资料中不存在的信息"
                )
            return (
                f"用户问题: {query}\n\n"
                f"当前检索结果相关性不足，请基于已有信息谨慎回答，"
                f"不要编造答案。如果无法回答，请明确说明。"
            )

        if sections:
            return (
                f"请基于以下来自不同知识库的参考资料，整合生成一份摘要回答。\n\n"
                f"---参考资料开始---\n"
                f"{ref_text}\n"
                f"---参考资料结束---\n\n"
                f"用户问题: {query}\n\n"
                f"要求:\n"
                f"1. 分别从各知识库中提取相关信息\n"
                f"2. 整合成一份连贯的摘要回答\n"
                f"3. 标注每条信息的来源知识库名称\n"
                f"4. 如果某个知识库中没有相关信息，请明确说明\n"
                f"5. 不要添加参考资料中不存在的信息\n"
                f"6. 回答应条理清晰，按知识库来源分点说明"
            )

        return (
            f"用户问题: {query}\n\n"
            f"当前没有检索到与您问题相关的知识库内容。"
            f"请明确告知用户未找到相关信息，避免编造答案。"
        )
