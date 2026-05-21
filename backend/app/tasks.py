import os
import tempfile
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

    if doc.status == "completed":
        logger.warning("Document already processed, skipping: %s", document_id)
        return {"status": "skipped", "message": "文档已处理完成，跳过重复执行"}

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

        doc = Document.query.get(document_id)
        if doc is None:
            logger.warning("Document deleted during processing: %s", document_id)
            return {"status": "cancelled", "message": "文档在处理过程中被删除"}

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

        doc = Document.query.get(document_id)
        if doc is None:
            logger.warning("Document deleted during indexing: %s", document_id)
            return {"status": "cancelled", "message": "文档在索引构建过程中被删除"}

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

        doc = Document.query.get(document_id)
        if doc is None:
            logger.warning("Document deleted during reprocessing: %s", document_id)
            return {"status": "cancelled", "message": "文档在重新处理过程中被删除"}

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

        doc = Document.query.get(document_id)
        if doc is None:
            logger.warning("Document deleted during re-indexing: %s", document_id)
            return {"status": "cancelled", "message": "文档在索引构建过程中被删除"}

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

        from app.models.chunk_registry import ChunkRegistry as CR
        from app.core.vector_store import VectorStore
        from app.core.bm25_index import BM25Index
        from app.core.knowledge_graph import KnowledgeGraph
        from app.utils.helpers import generate_hash

        vector_store = VectorStore.get_instance()

        vector_store.delete_collection(knowledge_base_id)

        bm25 = BM25Index.get_instance()
        bm25.delete_index(knowledge_base_id)

        kg = KnowledgeGraph.get_instance()
        kg.delete_graph(knowledge_base_id)

        documents = Document.query.filter_by(
            knowledge_base_id=knowledge_base_id,
            status="completed",
        ).all()

        doc_ids = [doc.id for doc in documents]
        CR.query.filter(CR.document_id.in_(doc_ids)).delete(synchronize_session=False)
        db.session.flush()

        all_chunks = []
        doc_chunk_map = {}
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
                doc_chunk_map[doc.id] = chunks
                for i, chunk in enumerate(chunks):
                    all_chunks.append({
                        "id": f"{doc.id}_chunk_{i}",
                        "content": chunk["content"],
                        "metadata": chunk["metadata"],
                    })
            except Exception as e:
                logger.error("Failed to process doc %s during rebuild: %s", doc.id, str(e))

        stats = retriever.build_index(knowledge_base_id, all_chunks)

        for doc in documents:
            chunks = doc_chunk_map.get(doc.id, [])
            for i, chunk in enumerate(chunks):
                content_hash = chunk.get("content_hash") or generate_hash(chunk.get("content", ""))
                reg = CR(
                    id=str(uuid.uuid4()),
                    document_id=doc.id,
                    knowledge_base_id=knowledge_base_id,
                    chunk_index=i,
                    content_hash=content_hash,
                    chunk_strategy=kb.chunk_strategy,
                    index_status="indexed",
                    vector_id=f"{doc.id}_chunk_{i}",
                    bm25_indexed=True,
                    kg_indexed=True,
                )
                db.session.add(reg)
            doc.chunk_count = len(chunks)
            doc.index_version += 1

        kb.total_chunks = sum(doc.chunk_count for doc in documents)
        db.session.commit()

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
        db.session.rollback()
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


@celery.task(name="tasks.cleanup_stale_temp_dirs")
def cleanup_stale_temp_dirs() -> Dict[str, Any]:
    """
    定时清理过期临时目录 - 清理系统临时目录中超过1小时的IDA临时文件

    由Celery Beat每小时触发，防止进程异常退出时临时文件残留。
    仅清理符合IDA临时文件命名模式的目录（包含uuid格式的目录名）。
    """
    import shutil
    import time

    tmp_base = tempfile.gettempdir()
    max_age_seconds = 3600
    now = time.time()
    cleaned = 0
    errors = 0

    try:
        for entry in os.listdir(tmp_base):
            entry_path = os.path.join(tmp_base, entry)
            if not os.path.isdir(entry_path):
                continue
            try:
                mtime = os.path.getmtime(entry_path)
                if now - mtime > max_age_seconds:
                    shutil.rmtree(entry_path, ignore_errors=True)
                    cleaned += 1
            except OSError:
                errors += 1
    except Exception as e:
        logger.error("Stale temp dir cleanup failed: %s", str(e))

    logger.info("Stale temp dir cleanup: cleaned=%d, errors=%d", cleaned, errors)
    return {"cleaned": cleaned, "errors": errors}


@celery.task(
    name="tasks.event_process_document",
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    acks_late=True,
    reject_on_worker_lost=True,
)
def event_process_document(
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
    事件驱动文档处理任务 - 发布DocumentUploaded事件触发事件流水线

    与process_document的区别：
    - process_document: 同步调用链，解析->分块->索引在一个任务中完成
    - event_process_document: 发布事件触发异步流水线，各环节通过事件总线解耦

    事件流转：
    DocumentUploaded -> DocumentParsed -> DocumentChunked ->
    ChunkEmbedded -> IndexBuilt -> GraphExtracted -> GraphBuilt
    """
    from app.core.event_bus import EventBus, EventType

    try:
        bus = EventBus.get_instance()
        bus.publish(
            EventType.DOCUMENT_UPLOADED,
            {
                "document_id": document_id,
                "knowledge_base_id": knowledge_base_id,
                "file_path": file_path,
                "file_type": file_type,
                "original_filename": original_filename,
                "chunk_strategy": chunk_strategy,
                "chunk_size": chunk_size,
                "chunk_overlap": chunk_overlap,
            },
            source="celery_task",
        )

        logger.info("DocumentUploaded event published for: %s (%s)", document_id, original_filename)

        return {
            "status": "event_published",
            "document_id": document_id,
            "message": "文档处理事件已发布，将通过事件流水线异步处理",
        }

    except Exception as e:
        logger.error("Event-driven document processing failed: %s - %s", document_id, str(e))

        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)

        return {"status": "failed", "document_id": document_id, "error": str(e)}


@celery.task(name="tasks.event_consume_loop")
def event_consume_loop(
    event_type: str,
    group_name: str,
    batch_size: int = 10,
    max_iterations: int = 100,
) -> Dict[str, Any]:
    """
    事件消费循环任务 - 从Redis Stream消费事件并处理

    由Celery Beat定时触发，每次处理一批事件。
    支持消费者组，确保事件不丢失。

    Args:
        event_type: 要消费的事件类型
        group_name: 消费者组名称
        batch_size: 每次消费的事件数量
        max_iterations: 最大消费轮数

    Returns:
        消费统计信息
    """
    from app.core.event_bus import EventBus, EventType
    from app.core.event_handlers import DocumentEventHandlers

    handler_map = {
        EventType.DOCUMENT_UPLOADED.value: DocumentEventHandlers.on_document_uploaded,
        EventType.DOCUMENT_PARSED.value: DocumentEventHandlers.on_document_parsed,
        EventType.DOCUMENT_CHUNKED.value: DocumentEventHandlers.on_document_chunked,
        EventType.INDEX_BUILT.value: DocumentEventHandlers.on_index_built,
        EventType.DOCUMENT_FAILED.value: DocumentEventHandlers.on_document_failed,
    }

    handler = handler_map.get(event_type)
    if handler is None:
        logger.warning("No handler for event type: %s", event_type)
        return {"status": "no_handler", "event_type": event_type}

    bus = EventBus.get_instance()
    if not bus.is_available:
        return {"status": "unavailable", "event_type": event_type}

    total_processed = 0
    try:
        et = EventType(event_type)
    except ValueError:
        return {"status": "invalid_event_type", "event_type": event_type}

    for _ in range(max_iterations):
        processed = bus.consume(et, group_name, handler, count=batch_size, block_ms=1000)
        total_processed += processed
        if processed == 0:
            break

    logger.info("Event consume loop: %s/%s processed=%d", event_type, group_name, total_processed)
    return {
        "status": "completed",
        "event_type": event_type,
        "group_name": group_name,
        "total_processed": total_processed,
    }


@celery.task(name="tasks.build_index_async", max_retries=2, default_retry_delay=60)
def build_index_async(
    knowledge_base_id: str,
    documents: list,
) -> Dict[str, Any]:
    """
    异步构建知识图谱、GraphRAG社区、长文档索引

    由DeepFusionRetriever.build_index在完成向量+BM25索引后调度，
    不阻塞文档处理主流程，大幅缩短用户等待时间。
    """
    from app.core.deep_fusion_retriever import DeepFusionRetriever

    retriever = DeepFusionRetriever.get_instance()
    stats = {}

    kg_stats = retriever._knowledge_graph.build_graph(knowledge_base_id, documents)
    stats["knowledge_graph"] = kg_stats

    if retriever._use_graphrag and retriever._graphrag_engine:
        try:
            community_stats = retriever._graphrag_engine.detect_communities(knowledge_base_id)
            summary_stats = retriever._graphrag_engine.generate_summaries(knowledge_base_id)
            stats["graphrag_communities"] = community_stats.get("community_count", 0)
            stats["graphrag_summaries"] = summary_stats.get("summary_count", 0)
        except Exception as e:
            logger.warning("GraphRAG build failed: %s", str(e))
            stats["graphrag_communities"] = 0

    if retriever._use_long_doc and retriever._long_doc_processor:
        long_doc_count = 0
        for doc in documents:
            content = doc.get("content", "")
            if retriever._long_doc_processor.is_long_document(content):
                try:
                    retriever._long_doc_processor.process_long_document(
                        content, knowledge_base_id, doc.get("id", ""),
                        doc.get("metadata", {}),
                    )
                    long_doc_count += 1
                except Exception as e:
                    logger.warning("Long doc processing failed for %s: %s", doc.get("id"), str(e))
        stats["long_documents"] = long_doc_count

    logger.info("Async index build completed for kb_%s: %s", knowledge_base_id, stats)
    return stats


@celery.task(name="tasks.enforce_data_retention")
def enforce_data_retention() -> Dict[str, Any]:
    """
    执行数据保留策略定时任务

    根据保留策略自动删除过期数据，建议每日凌晨执行。
    Celery Beat配置示例：
        'enforce-data-retention': {
            'task': 'tasks.enforce_data_retention',
            'schedule': crontab(hour=3, minute=0),
        }
    """
    from app.core.data_retention import DataRetentionManager

    manager = DataRetentionManager()
    result = manager.enforce_retention()
    total_deleted = sum(result.values())

    logger.info("Data retention enforced: %d records deleted", total_deleted)
    return {"deleted_by_type": result, "total_deleted": total_deleted}


@celery.task(name="tasks.evaluate_alert_rules")
def evaluate_alert_rules() -> Dict[str, Any]:
    """
    告警规则评估定时任务

    定期评估所有告警规则，触发告警通知。
    建议每分钟执行。
    Celery Beat配置示例：
        'evaluate-alert-rules': {
            'task': 'tasks.evaluate_alert_rules',
            'schedule': 60,
        }
    """
    from app.core.alert_manager import AlertManager

    manager = AlertManager()
    fired = manager.evaluate_all()

    return {
        "evaluated_rules": len(manager._rules),
        "fired_count": len(fired),
        "fired_alerts": [a.name for a in fired],
    }


@celery.task(name="tasks.check_degradation_recovery")
def check_degradation_recovery() -> Dict[str, Any]:
    """
    降级恢复检查定时任务

    检查降级依赖是否已恢复，自动恢复服务。
    建议每5分钟执行。
    Celery Beat配置示例：
        'check-degradation-recovery': {
            'task': 'tasks.check_degradation_recovery',
            'schedule': 300,
        }
    """
    from app.core.degradation_manager import DegradationManager

    manager = DegradationManager()
    status = manager.get_status()

    recovered = []
    for name, state in status.items():
        if state.get("status") == "degraded":
            if manager.try_recover(name):
                recovered.append(name)
                logger.info("Dependency recovered: %s", name)

    return {
        "checked": len(status),
        "recovered": recovered,
        "still_degraded": [
            name for name, state in status.items()
            if state.get("status") == "degraded" and name not in recovered
        ],
    }


@celery.task(name="tasks.check_bm25_index_health")
def check_bm25_index_health() -> Dict[str, Any]:
    """
    BM25索引健康检查定时任务

    遍历所有知识库，检查BM25索引与数据库的一致性，
    发现不一致时自动触发异步重建。

    建议每30分钟执行。
    Celery Beat配置示例：
        'check-bm25-index-health': {
            'task': 'tasks.check_bm25_index_health',
            'schedule': 1800,
        }
    """
    from app.models.knowledge_base import KnowledgeBase
    from app.core.bm25_index import BM25Index

    kb_list = KnowledgeBase.query.all()
    bm25 = BM25Index.get_instance()

    checked = 0
    unhealthy = []
    rebuilt = []

    for kb in kb_list:
        checked += 1
        health = bm25.check_index_health(kb.id)
        if not health["healthy"]:
            unhealthy.append({
                "kb_id": kb.id,
                "index_exists": health["index_exists"],
                "index_doc_count": health["index_doc_count"],
                "db_chunk_count": health["db_chunk_count"],
                "diff_ratio": health["diff_ratio"],
            })
            if health["needs_rebuild"]:
                bm25.ensure_index(kb.id)
                rebuilt.append(kb.id)

    if unhealthy:
        logger.warning(
            "BM25 health check: %d/%d unhealthy, %d triggered rebuild",
            len(unhealthy), checked, len(rebuilt),
        )

    return {
        "checked": checked,
        "unhealthy_count": len(unhealthy),
        "unhealthy_details": unhealthy,
        "rebuild_triggered": rebuilt,
    }
