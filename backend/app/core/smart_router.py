from typing import Any, Dict, Generator, List, Optional

from app.core.intent_detector import IntentDetector, IntentType
from app.core.agent_graph import AgentGraph
from app.core.deep_fusion_retriever import DeepFusionRetriever
from app.core.llm_client import LLMClient
from app.core.tool_registry import AgentToolRegistry
from app.core.tracing import get_trace_id
from app.utils.logger import logger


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

    def route(
        self,
        query: str,
        knowledge_base_id: Optional[str] = None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        has_files: bool = False,
        file_contexts: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        from app.core.tracing import Span

        with Span("smart_router.route", attributes={"query_length": len(query), "has_kb": knowledge_base_id is not None}):
            intent, intent_info = IntentDetector.detect(query, has_files=has_files)
            logger.info("SmartRouter: query='%s' → intent=%s, info=%s", query[:50], intent.value, intent_info)

            if intent == IntentType.KNOWLEDGE_QA:
                return self._handle_rag_query(query, knowledge_base_id, user_id, session_id, has_files=has_files, file_contexts=file_contexts)
            elif intent == IntentType.TOOL_CALL:
                return self._handle_agent_query(query, knowledge_base_id, user_id, session_id, intent_info=intent_info)
            elif intent == IntentType.CHITCHAT:
                return self._handle_chitchat(query, user_id, session_id)
            else:
                return self._handle_rag_query(query, knowledge_base_id, user_id, session_id, has_files=has_files, file_contexts=file_contexts)

    def route_stream(
        self,
        query: str,
        knowledge_base_id: Optional[str] = None,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        has_files: bool = False,
        file_contexts: Optional[List[Dict]] = None,
    ) -> Generator[Dict[str, Any], None, None]:
        intent, intent_info = IntentDetector.detect(query, has_files=has_files)
        logger.info("SmartRouter stream: query='%s' → intent=%s, info=%s", query[:50], intent.value, intent_info)

        yield {"type": "route", "data": {"intent": intent.value, "info": intent_info}}

        try:
            if intent == IntentType.KNOWLEDGE_QA:
                yield from self._handle_rag_query_stream(query, knowledge_base_id, user_id, session_id, has_files=has_files, file_contexts=file_contexts)
            elif intent == IntentType.TOOL_CALL:
                yield from self._handle_agent_query_stream(query, knowledge_base_id, user_id, session_id, intent_info=intent_info)
            elif intent == IntentType.CHITCHAT:
                yield from self._handle_chitchat_stream(query, user_id, session_id)
            else:
                yield from self._handle_rag_query_stream(query, knowledge_base_id, user_id, session_id, has_files=has_files, file_contexts=file_contexts)
        except Exception as e:
            logger.error("SmartRouter stream error: %s", str(e), exc_info=True)
            yield {"type": "error", "data": {"message": f"处理过程中出现错误: {str(e)}"}}

    def _handle_rag_query(
        self, query: str, knowledge_base_id: Optional[str], user_id: Optional[str], session_id: Optional[str], has_files: bool = False, file_contexts: Optional[List[Dict]] = None
    ) -> Dict[str, Any]:
        sources = []
        context = ""
        has_degradation = False

        kb_ids = self._resolve_kb_ids(knowledge_base_id, user_id, has_files)
        if kb_ids:
            try:
                all_results = []
                for kb_id in kb_ids:
                    results = self._retriever.retrieve(kb_id, query, top_k=5)
                    all_results.extend(results)
                has_degradation, all_results = self._filter_degradation_marker(all_results)
                all_results.sort(key=lambda x: x.get("score", 0), reverse=True)
                sources = all_results[:10]
                context = "\n\n".join(
                    f"[来源{i+1}] {r.get('content', '')}" for i, r in enumerate(sources)
                )
            except Exception as e:
                logger.error("RAG retrieval failed: %s", str(e))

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
        self, query: str, knowledge_base_id: Optional[str], user_id: Optional[str], session_id: Optional[str], has_files: bool = False, file_contexts: Optional[List[Dict]] = None
    ) -> Generator[Dict[str, Any], None, None]:
        sources = []
        context = ""
        has_degradation = False

        kb_ids = self._resolve_kb_ids(knowledge_base_id, user_id, has_files)
        if kb_ids:
            try:
                all_results = []
                for kb_id in kb_ids:
                    results = self._retriever.retrieve(kb_id, query, top_k=5)
                    all_results.extend(results)
                has_degradation, all_results = self._filter_degradation_marker(all_results)
                all_results.sort(key=lambda x: x.get("score", 0), reverse=True)
                sources = all_results[:10]
                context = "\n\n".join(
                    f"[来源{i+1}] {r.get('content', '')}" for i, r in enumerate(sources)
                )
                yield {"type": "sources", "data": sources}
            except Exception as e:
                logger.error("RAG retrieval failed: %s", str(e))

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
        messages = [
            {"role": "system", "content": "你是一个友好的智能助手，请简洁地回复用户的闲聊。"},
            {"role": "user", "content": query},
        ]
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
        messages = [
            {"role": "system", "content": "你是一个友好的智能助手，请简洁地回复用户的闲聊。"},
            {"role": "user", "content": query},
        ]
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
