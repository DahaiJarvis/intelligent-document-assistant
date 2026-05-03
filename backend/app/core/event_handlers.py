"""
事件处理器 - 文档处理流水线的事件驱动实现

将文档处理流程从同步调用链重构为事件驱动的异步流水线：
DocumentUploaded -> DocumentParsed -> DocumentChunked ->
ChunkEmbedded -> IndexBuilt -> GraphExtracted -> GraphBuilt

每个处理器订阅上游事件，处理后发布下游事件，模块间完全解耦。
新增处理环节只需订阅已有事件并发布新事件，零侵入。
"""

import uuid

from app.core.event_bus import EventBus, Event, EventType
from app.utils.logger import logger


class DocumentEventHandlers:
    """
    文档处理事件处理器集合

    职责：
    1. 处理文档上传事件 -> 解析文档 -> 发布DocumentParsed事件
    2. 处理文档解析事件 -> 分块 -> 发布DocumentChunked事件
    3. 处理分块事件 -> 向量化+索引构建 -> 发布IndexBuilt事件
    4. 处理索引构建事件 -> 知识图谱构建 -> 发布GraphBuilt事件
    """

    @staticmethod
    def on_document_uploaded(event: Event) -> None:
        """
        处理文档上传事件 - 解析文档

        接收DocumentUploaded事件，解析文档提取文本，
        完成后发布DocumentParsed事件。
        """
        payload = event.payload
        document_id = payload.get("document_id")
        knowledge_base_id = payload.get("knowledge_base_id")
        file_path = payload.get("file_path")
        file_type = payload.get("file_type")
        original_filename = payload.get("original_filename")

        if not all([document_id, file_path, file_type]):
            logger.error("Invalid DocumentUploaded event: missing required fields")
            return

        try:
            from app.core.document_processor import DocumentProcessor
            from app.extensions import db
            from app.models.document import Document

            processor = DocumentProcessor.get_instance()
            parsed = processor.parse_document(file_path, file_type)

            doc = Document.query.get(document_id)
            if doc:
                doc.status = "parsed"
                db.session.commit()

            bus = EventBus.get_instance()
            bus.publish(
                EventType.DOCUMENT_PARSED,
                {
                    "document_id": document_id,
                    "knowledge_base_id": knowledge_base_id,
                    "original_filename": original_filename,
                    "parsed_text": parsed.get("text", ""),
                    "sections": parsed.get("sections", []),
                    "file_type": file_type,
                },
                source="document_event_handler",
            )

            logger.info(
                "Document parsed event published: %s (%s)",
                document_id, original_filename,
            )

        except Exception as e:
            logger.error("Document parse handler failed: %s - %s", document_id, str(e))
            _publish_failure(document_id, knowledge_base_id, str(e), "parse")

    @staticmethod
    def on_document_parsed(event: Event) -> None:
        """
        处理文档解析事件 - 分块

        接收DocumentParsed事件，按策略分块，
        完成后发布DocumentChunked事件。
        """
        payload = event.payload
        document_id = payload.get("document_id")
        knowledge_base_id = payload.get("knowledge_base_id")
        parsed_text = payload.get("parsed_text", "")
        sections = payload.get("sections", [])
        original_filename = payload.get("original_filename")

        if not document_id or not parsed_text:
            logger.error("Invalid DocumentParsed event: missing required fields")
            return

        try:
            from app.core.document_processor import DocumentProcessor
            from app.models.knowledge_base import KnowledgeBase

            processor = DocumentProcessor.get_instance()

            kb = KnowledgeBase.query.get(knowledge_base_id)
            chunk_strategy = kb.chunk_strategy if kb else "by_semantic"
            chunk_size = kb.chunk_size if kb else 512
            chunk_overlap = kb.chunk_overlap if kb else 50

            chunk_kwargs = {
                "text": parsed_text,
                "strategy": chunk_strategy,
                "chunk_size": chunk_size,
                "chunk_overlap": chunk_overlap,
                "metadata": {
                    "document_id": document_id,
                    "knowledge_base_id": knowledge_base_id,
                    "filename": original_filename,
                },
            }
            if sections:
                chunk_kwargs["sections"] = sections

            chunks = processor.chunk_text(**chunk_kwargs)

            chunk_docs = [
                {
                    "id": f"{document_id}_chunk_{i}",
                    "content": chunk["content"],
                    "metadata": chunk["metadata"],
                }
                for i, chunk in enumerate(chunks)
            ]

            bus = EventBus.get_instance()
            bus.publish(
                EventType.DOCUMENT_CHUNKED,
                {
                    "document_id": document_id,
                    "knowledge_base_id": knowledge_base_id,
                    "original_filename": original_filename,
                    "chunk_docs": chunk_docs,
                    "chunk_count": len(chunks),
                    "chunk_strategy": chunk_strategy,
                },
                source="document_event_handler",
            )

            logger.info(
                "Document chunked event published: %s (%d chunks)",
                document_id, len(chunks),
            )

        except Exception as e:
            logger.error("Document chunk handler failed: %s - %s", document_id, str(e))
            _publish_failure(document_id, knowledge_base_id, str(e), "chunk")

    @staticmethod
    def on_document_chunked(event: Event) -> None:
        """
        处理文档分块事件 - 向量化和索引构建

        接收DocumentChunked事件，构建向量索引、BM25索引，
        完成后发布IndexBuilt事件。
        """
        payload = event.payload
        document_id = payload.get("document_id")
        knowledge_base_id = payload.get("knowledge_base_id")
        chunk_docs = payload.get("chunk_docs", [])
        chunk_count = payload.get("chunk_count", 0)
        chunk_strategy = payload.get("chunk_strategy", "by_semantic")

        if not document_id or not chunk_docs:
            logger.error("Invalid DocumentChunked event: missing required fields")
            return

        try:
            from app.core.deep_fusion_retriever import DeepFusionRetriever
            from app.extensions import db
            from app.models.chunk_registry import ChunkRegistry as CR
            from app.models.document import Document
            from app.models.knowledge_base import KnowledgeBase
            from app.utils.helpers import generate_hash

            retriever = DeepFusionRetriever.get_instance()
            stats = retriever.build_index(knowledge_base_id, chunk_docs)

            for i, chunk_doc in enumerate(chunk_docs):
                content = chunk_doc.get("content", "")
                content_hash = generate_hash(content)
                reg = CR(
                    id=str(uuid.uuid4()),
                    document_id=document_id,
                    knowledge_base_id=knowledge_base_id,
                    chunk_index=i,
                    content_hash=content_hash,
                    chunk_strategy=chunk_strategy,
                    index_status="indexed",
                    vector_id=chunk_doc.get("id", f"{document_id}_chunk_{i}"),
                    bm25_indexed=True,
                    kg_indexed=True,
                )
                db.session.add(reg)

            doc = Document.query.get(document_id)
            if doc:
                doc.chunk_count = chunk_count
                doc.status = "indexed"
                doc.index_version += 1

            kb = KnowledgeBase.query.get(knowledge_base_id)
            if kb:
                kb.document_count += 1
                kb.total_chunks += chunk_count

            db.session.commit()

            bus = EventBus.get_instance()
            bus.publish(
                EventType.INDEX_BUILT,
                {
                    "document_id": document_id,
                    "knowledge_base_id": knowledge_base_id,
                    "chunk_count": chunk_count,
                    "index_stats": stats,
                },
                source="document_event_handler",
            )

            logger.info(
                "Index built event published: %s (%d chunks)",
                document_id, chunk_count,
            )

        except Exception as e:
            logger.error("Index build handler failed: %s - %s", document_id, str(e))
            from app.extensions import db
            db.session.rollback()
            _publish_failure(document_id, knowledge_base_id, str(e), "index")

    @staticmethod
    def on_index_built(event: Event) -> None:
        """
        处理索引构建事件 - 知识图谱构建

        接收IndexBuilt事件，构建知识图谱，
        完成后发布GraphBuilt事件。
        """
        payload = event.payload
        document_id = payload.get("document_id")
        knowledge_base_id = payload.get("knowledge_base_id")

        if not document_id:
            return

        try:
            from app.core.knowledge_graph import KnowledgeGraph
            from app.core.document_processor import DocumentProcessor
            from app.models.document import Document
            from app.extensions import db

            doc = Document.query.get(document_id)
            if not doc:
                return

            processor = DocumentProcessor.get_instance()
            parsed = processor.parse_document(doc.file_path, doc.file_type)

            chunk_kwargs = {
                "text": parsed.get("text", ""),
                "strategy": "by_semantic",
                "chunk_size": 512,
                "chunk_overlap": 50,
                "metadata": {
                    "document_id": document_id,
                    "knowledge_base_id": knowledge_base_id,
                    "filename": doc.original_filename,
                },
            }
            if parsed.get("sections"):
                chunk_kwargs["sections"] = parsed["sections"]

            chunks = processor.chunk_text(**chunk_kwargs)

            kg_docs = [
                {
                    "id": f"{document_id}_chunk_{i}",
                    "content": chunk["content"],
                    "metadata": chunk["metadata"],
                }
                for i, chunk in enumerate(chunks)
            ]

            kg = KnowledgeGraph.get_instance()
            kg_stats = kg.build_graph(knowledge_base_id, kg_docs)

            doc.status = "completed"
            db.session.commit()

            bus = EventBus.get_instance()
            bus.publish(
                EventType.GRAPH_BUILT,
                {
                    "document_id": document_id,
                    "knowledge_base_id": knowledge_base_id,
                    "graph_stats": kg_stats,
                },
                source="document_event_handler",
            )

            logger.info("Graph built event published: %s", document_id)

        except Exception as e:
            logger.warning("Graph build handler failed (non-critical): %s - %s", document_id, str(e))
            try:
                from app.extensions import db
                from app.models.document import Document
                doc = Document.query.get(document_id)
                if doc and doc.status != "completed":
                    doc.status = "completed"
                    db.session.commit()
            except Exception:
                pass

    @staticmethod
    def on_document_failed(event: Event) -> None:
        """处理文档处理失败事件"""
        payload = event.payload
        document_id = payload.get("document_id")
        error_message = payload.get("error_message", "未知错误")
        stage = payload.get("stage", "unknown")

        try:
            from app.extensions import db
            from app.models.document import Document

            doc = Document.query.get(document_id)
            if doc:
                doc.status = "failed"
                doc.error_message = f"[{stage}] {error_message}"
                db.session.commit()

            logger.error("Document processing failed: %s at stage %s - %s", document_id, stage, error_message)
        except Exception as e:
            logger.error("Failed to handle document failure event: %s", str(e))


def _publish_failure(
    document_id: str,
    knowledge_base_id: str,
    error_message: str,
    stage: str,
) -> None:
    """发布文档处理失败事件"""
    try:
        bus = EventBus.get_instance()
        bus.publish(
            EventType.DOCUMENT_FAILED,
            {
                "document_id": document_id,
                "knowledge_base_id": knowledge_base_id,
                "error_message": error_message,
                "stage": stage,
            },
            source="document_event_handler",
        )
    except Exception as e:
        logger.error("Failed to publish failure event: %s", str(e))


def register_event_handlers() -> None:
    """
    注册所有事件处理器

    在应用启动时调用，建立事件驱动的文档处理流水线。
    """
    bus = EventBus.get_instance()

    bus.subscribe(EventType.DOCUMENT_UPLOADED, DocumentEventHandlers.on_document_uploaded)
    bus.subscribe(EventType.DOCUMENT_PARSED, DocumentEventHandlers.on_document_parsed)
    bus.subscribe(EventType.DOCUMENT_CHUNKED, DocumentEventHandlers.on_document_chunked)
    bus.subscribe(EventType.INDEX_BUILT, DocumentEventHandlers.on_index_built)
    bus.subscribe(EventType.DOCUMENT_FAILED, DocumentEventHandlers.on_document_failed)

    bus.subscribe(EventType.GRAPH_BUILT, CacheInvalidationHandler.on_kb_updated)
    bus.subscribe(EventType.KNOWLEDGE_BASE_UPDATED, CacheInvalidationHandler.on_kb_updated)

    logger.info("Document event handlers registered")


class CacheInvalidationHandler:
    """缓存失效处理器 - 知识库更新时统一失效各组件缓存"""

    @staticmethod
    def on_kb_updated(event: Event) -> None:
        """知识库更新时失效所有相关缓存"""
        payload = event.payload
        knowledge_base_id = payload.get("knowledge_base_id")
        if not knowledge_base_id:
            return

        CacheInvalidationHandler._invalidate_retrieval_cache(knowledge_base_id)
        CacheInvalidationHandler._invalidate_kg_cache(knowledge_base_id)
        CacheInvalidationHandler._invalidate_bm25_cache(knowledge_base_id)
        CacheInvalidationHandler._invalidate_graphrag_cache(knowledge_base_id)
        CacheInvalidationHandler._invalidate_embedding_cache(knowledge_base_id)

        logger.info("Cache invalidated for kb_%s on event %s", knowledge_base_id, event.event_type)

    @staticmethod
    def _invalidate_retrieval_cache(knowledge_base_id: str) -> None:
        """失效检索缓存"""
        try:
            from app.core.deep_fusion_retriever import DeepFusionRetriever
            retriever = DeepFusionRetriever.get_instance()
            retriever.invalidate_cache(knowledge_base_id)
        except Exception as e:
            logger.debug("Retrieval cache invalidation skipped: %s", str(e))

    @staticmethod
    def _invalidate_kg_cache(knowledge_base_id: str) -> None:
        """失效知识图谱内存缓存"""
        try:
            from app.core.knowledge_graph import KnowledgeGraph
            kg = KnowledgeGraph.get_instance()
            kg.invalidate_cache(knowledge_base_id)
        except Exception as e:
            logger.debug("KG cache invalidation skipped: %s", str(e))

    @staticmethod
    def _invalidate_bm25_cache(knowledge_base_id: str) -> None:
        """失效BM25索引缓存"""
        try:
            from app.core.bm25_index import BM25Index
            bm25 = BM25Index.get_instance()
            bm25.delete_index(knowledge_base_id)
        except Exception as e:
            logger.debug("BM25 cache invalidation skipped: %s", str(e))

    @staticmethod
    def _invalidate_graphrag_cache(knowledge_base_id: str) -> None:
        """失效GraphRAG社区缓存"""
        try:
            from app.core.graphrag_engine import GraphRAGEngine
            engine = GraphRAGEngine.get_instance()
            engine.invalidate_cache(knowledge_base_id)
        except Exception as e:
            logger.debug("GraphRAG cache invalidation skipped: %s", str(e))

    @staticmethod
    def _invalidate_embedding_cache(knowledge_base_id: str) -> None:
        """清除Embedding缓存（知识库更新后向量可能变化）"""
        try:
            from app.core.embedding_manager import EmbeddingManager
            em = EmbeddingManager.get_instance()
            em.clear_cache()
        except Exception as e:
            logger.debug("Embedding cache invalidation skipped: %s", str(e))
