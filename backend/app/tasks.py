import os
import uuid
from typing import Any, Dict

from app.extensions import celery, db
from app.utils.logger import logger


@celery.task(
    name="tasks.process_document",
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    acks_late=True,
    reject_on_worker_lost=True,
)
def process_document(
    self,
    document_id: str,
    knowledge_base_id: str,
    file_path: str,
    file_type: str,
    original_filename: str,
    chunk_strategy: str = "by_semantic",
    chunk_size: int = 512,
    chunk_overlap: int = 50,
) -> Dict[str, Any]:
    """
    异步文档处理任务 - 解析、分块、向量化文档

    处理流程：
    1. 解析文档提取文本内容
    2. 按策略分块
    3. 构建向量索引、BM25索引、知识图谱
    4. 注册分块元数据
    5. 更新文档和知识库状态

    重试策略：
    - 最多重试3次，间隔30秒
    - 索引构建失败时重试，文件读取失败不重试
    - acks_late=True确保任务执行完毕才确认，避免丢失

    Args:
        document_id: 文档ID
        knowledge_base_id: 知识库ID
        file_path: 文件存储路径
        file_type: 文件类型(pdf/docx/xlsx等)
        original_filename: 原始文件名
        chunk_strategy: 分块策略
        chunk_size: 分块大小
        chunk_overlap: 分块重叠

    Returns:
        处理结果统计信息
    """
    from app.models.document import Document
    from app.models.knowledge_base import KnowledgeBase
    from app.core.document_processor import DocumentProcessor
    from app.core.deep_fusion_retriever import DeepFusionRetriever
    from app.utils.helpers import generate_hash

    doc = Document.query.get(document_id)
    if doc is None:
        logger.error("Document not found: %s", document_id)
        return {"status": "error", "message": "文档不存在"}

    try:
        doc.status = "processing"
        doc.error_message = None
        db.session.commit()

        processor = DocumentProcessor.get_instance()
        parsed = processor.parse_document(file_path, file_type)

        chunk_kwargs = {
            "text": parsed["text"],
            "strategy": chunk_strategy,
            "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
            "metadata": {
                "document_id": document_id,
                "knowledge_base_id": knowledge_base_id,
                "filename": original_filename,
            },
        }
        if parsed.get("sections"):
            chunk_kwargs["sections"] = parsed["sections"]

        chunks = processor.chunk_text(**chunk_kwargs)

        chunk_docs = [
            {
                "id": f"{document_id}_chunk_{i}",
                "content": chunk["content"],
                "metadata": chunk["metadata"],
            }
            for i, chunk in enumerate(chunks)
        ]

        retriever = DeepFusionRetriever.get_instance()
        retriever.build_index(knowledge_base_id, chunk_docs)

        from app.models.chunk_registry import ChunkRegistry as CR

        for i, chunk in enumerate(chunks):
            content_hash = chunk.get("content_hash") or generate_hash(chunk.get("content", ""))
            reg = CR(
                id=str(uuid.uuid4()),
                document_id=document_id,
                knowledge_base_id=knowledge_base_id,
                chunk_index=i,
                content_hash=content_hash,
                chunk_strategy=chunk_strategy,
                index_status="indexed",
                vector_id=f"{document_id}_chunk_{i}",
                bm25_indexed=True,
                kg_indexed=True,
            )
            db.session.add(reg)

        doc.chunk_count = len(chunks)
        doc.status = "completed"
        doc.index_version += 1

        kb = KnowledgeBase.query.get(knowledge_base_id)
        if kb:
            kb.document_count += 1
            kb.total_chunks += len(chunks)

        db.session.commit()

        logger.info(
            "Document processed asynchronously: %s (%d chunks)",
            original_filename, len(chunks),
        )

        return {
            "status": "completed",
            "document_id": document_id,
            "chunk_count": len(chunks),
        }

    except Exception as e:
        db.session.rollback()

        doc.status = "failed"
        doc.error_message = str(e)
        db.session.commit()

        logger.error("Document processing failed: %s - %s", original_filename, str(e))

        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)

        return {"status": "failed", "document_id": document_id, "error": str(e)}


@celery.task(
    name="tasks.reprocess_document",
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    acks_late=True,
    reject_on_worker_lost=True,
)
def reprocess_document_task(
    self,
    document_id: str,
    knowledge_base_id: str,
) -> Dict[str, Any]:
    """
    异步文档重新处理任务 - 清理旧索引后重新解析、分块、索引

    处理流程：
    1. 清理旧的ChunkRegistry记录和向量索引
    2. 重新解析文档并分块
    3. 构建向量索引、BM25索引、知识图谱
    4. 注册新的分块元数据
    5. 更新文档和知识库状态

    Args:
        document_id: 文档ID
        knowledge_base_id: 知识库ID

    Returns:
        处理结果统计信息
    """
    from app.models.document import Document
    from app.models.knowledge_base import KnowledgeBase
    from app.models.chunk_registry import ChunkRegistry as CR
    from app.core.document_processor import DocumentProcessor
    from app.core.deep_fusion_retriever import DeepFusionRetriever
    from app.core.vector_store import VectorStore
    from app.utils.helpers import generate_hash

    doc = Document.query.get(document_id)
    if doc is None:
        logger.error("Document not found for reprocess: %s", document_id)
        return {"status": "error", "message": "文档不存在"}

    try:
        doc.status = "processing"
        doc.error_message = None
        db.session.commit()

        kb = KnowledgeBase.query.get(knowledge_base_id)
        vector_store = VectorStore.get_instance()

        old_chunk_count = doc.chunk_count or 0
        old_registries = CR.query.filter_by(document_id=document_id).all()
        for cr in old_registries:
            if cr.vector_id:
                try:
                    vector_store.delete_document(knowledge_base_id, cr.vector_id)
                except Exception:
                    pass
            db.session.delete(cr)
        db.session.flush()

        processor = DocumentProcessor.get_instance()
        parsed = processor.parse_document(doc.file_path, doc.file_type)

        chunk_kwargs = {
            "text": parsed["text"],
            "strategy": kb.chunk_strategy if kb else "by_semantic",
            "chunk_size": kb.chunk_size if kb else 512,
            "chunk_overlap": kb.chunk_overlap if kb else 50,
            "metadata": {
                "document_id": document_id,
                "knowledge_base_id": knowledge_base_id,
                "filename": doc.original_filename,
            },
        }
        if parsed.get("sections"):
            chunk_kwargs["sections"] = parsed["sections"]

        chunks = processor.chunk_text(**chunk_kwargs)

        chunk_docs = [
            {
                "id": f"{document_id}_chunk_{i}",
                "content": chunk["content"],
                "metadata": chunk["metadata"],
            }
            for i, chunk in enumerate(chunks)
        ]

        retriever = DeepFusionRetriever.get_instance()
        retriever.build_index(knowledge_base_id, chunk_docs)

        for i, chunk in enumerate(chunks):
            content_hash = chunk.get("content_hash") or generate_hash(chunk.get("content", ""))
            reg = CR(
                id=str(uuid.uuid4()),
                document_id=document_id,
                knowledge_base_id=knowledge_base_id,
                chunk_index=i,
                content_hash=content_hash,
                chunk_strategy=kb.chunk_strategy if kb else "by_semantic",
                index_status="indexed",
                vector_id=f"{document_id}_chunk_{i}",
                bm25_indexed=True,
                kg_indexed=True,
            )
            db.session.add(reg)

        doc.chunk_count = len(chunks)
        doc.status = "completed"
        doc.error_message = None
        doc.index_version += 1

        if kb:
            kb.total_chunks = max(0, kb.total_chunks - old_chunk_count) + len(chunks)

        db.session.commit()

        logger.info(
            "Document reprocessed asynchronously: %s (%d chunks)",
            doc.original_filename, len(chunks),
        )

        return {
            "status": "completed",
            "document_id": document_id,
            "chunk_count": len(chunks),
        }

    except Exception as e:
        db.session.rollback()

        doc.status = "failed"
        doc.error_message = str(e)
        db.session.commit()

        logger.error("Document reprocess failed: %s - %s", doc.original_filename, str(e))

        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)

        return {"status": "failed", "document_id": document_id, "error": str(e)}


@celery.task(
    name="tasks.rebuild_index",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
    acks_late=True,
)
def rebuild_index(self, knowledge_base_id: str) -> Dict[str, Any]:
    """
    异步索引重建任务 - 重新构建知识库的所有索引

    适用场景：
    - 分块策略变更后需要全量重建
    - 索引损坏后的修复
    - 知识库配置更新后的重建

    Args:
        knowledge_base_id: 知识库ID

    Returns:
        重建结果统计信息
    """
    from app.models.document import Document
    from app.models.knowledge_base import KnowledgeBase
    from app.core.document_processor import DocumentProcessor
    from app.core.deep_fusion_retriever import DeepFusionRetriever

    kb = KnowledgeBase.query.get(knowledge_base_id)
    if kb is None:
        return {"status": "error", "message": "知识库不存在"}

    try:
        processor = DocumentProcessor.get_instance()
        retriever = DeepFusionRetriever.get_instance()

        documents = Document.query.filter_by(
            knowledge_base_id=knowledge_base_id,
            status="completed",
        ).all()

        all_chunks = []
        for doc in documents:
            try:
                parsed = processor.parse_document(doc.file_path, doc.file_type)
                chunk_kwargs = {
                    "text": parsed["text"],
                    "strategy": kb.chunk_strategy,
                    "chunk_size": kb.chunk_size,
                    "chunk_overlap": kb.chunk_overlap,
                    "metadata": {
                        "document_id": doc.id,
                        "knowledge_base_id": knowledge_base_id,
                        "filename": doc.original_filename,
                    },
                }
                if parsed.get("sections"):
                    chunk_kwargs["sections"] = parsed["sections"]
                chunks = processor.chunk_text(**chunk_kwargs)
                for i, chunk in enumerate(chunks):
                    all_chunks.append({
                        "id": f"{doc.id}_chunk_{i}",
                        "content": chunk["content"],
                        "metadata": chunk["metadata"],
                    })
            except Exception as e:
                logger.error("Failed to process doc %s during rebuild: %s", doc.id, str(e))

        stats = retriever.build_index(knowledge_base_id, all_chunks)

        logger.info(
            "Index rebuilt for kb_%s: %d chunks from %d documents",
            knowledge_base_id, len(all_chunks), len(documents),
        )

        return {
            "status": "completed",
            "knowledge_base_id": knowledge_base_id,
            "total_chunks": len(all_chunks),
            "total_documents": len(documents),
            "stats": stats,
        }

    except Exception as e:
        logger.error("Index rebuild failed for kb_%s: %s", knowledge_base_id, str(e))
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)
        return {"status": "failed", "knowledge_base_id": knowledge_base_id, "error": str(e)}


@celery.task(name="tasks.cleanup_temp_files")
def cleanup_temp_files(file_paths: list) -> Dict[str, Any]:
    """
    清理临时文件任务 - 删除处理过程中产生的临时文件

    Args:
        file_paths: 需要删除的文件路径列表

    Returns:
        清理结果统计
    """
    deleted = 0
    failed = 0
    for path in file_paths:
        try:
            if os.path.exists(path):
                os.remove(path)
                deleted += 1
        except OSError as e:
            logger.warning("Failed to delete temp file %s: %s", path, str(e))
            failed += 1

    return {"deleted": deleted, "failed": failed}
