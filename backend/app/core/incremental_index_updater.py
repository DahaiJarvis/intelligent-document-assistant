import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from app.extensions import db
from app.models.chunk_registry import ChunkRegistry
from app.core.document_processor import DocumentProcessor
from app.core.deep_fusion_retriever import DeepFusionRetriever
from app.core.embedding_manager import EmbeddingManager
from app.core.vector_store import VectorStore
from app.core.bm25_index import BM25Index
from app.core.knowledge_graph import KnowledgeGraph
from app.services.base import SingletonService
from app.utils.logger import logger
from app.utils.helpers import generate_hash


class IncrementalIndexUpdater(SingletonService):
    """
    增量索引更新器 - 只更新发生变化的文档分块

    核心思路：
    1. 文档上传时，计算每个分块的content_hash
    2. 与ChunkRegistry中已有的hash对比
    3. 只对新增/修改的分块执行索引操作
    4. 删除已不存在的旧分块索引

    优势：
    - 节省Embedding API调用：未变化的分块不需要重新计算向量
    - 节省索引时间：只处理变化部分
    - 保持索引一致性：通过状态追踪确保所有分块都被正确索引

    增量更新流程：
    1. 解析文档 → 分块 → 计算hash
    2. 查询ChunkRegistry获取已有分块
    3. 对比hash，识别 added/modified/deleted/unchanged
    4. 对added/modified分块：计算向量 → 写入索引 → 更新状态
    5. 对deleted分块：从索引中删除 → 删除记录
    """

    def initialize(self):
        self._doc_processor = DocumentProcessor.get_instance()
        self._retriever = DeepFusionRetriever.get_instance()
        self._embedding_manager = EmbeddingManager.get_instance()
        self._vector_store = VectorStore.get_instance()
        self._bm25_index = BM25Index.get_instance()
        self._kg = KnowledgeGraph.get_instance()

    def update_document_index(
        self,
        knowledge_base_id: str,
        document_id: str,
        file_path: str,
        file_type: str,
        metadata: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """
        增量更新文档索引

        Args:
            knowledge_base_id: 知识库ID
            document_id: 文档ID
            file_path: 文档文件路径
            file_type: 文件类型
            metadata: 文档元数据

        Returns:
            更新统计信息
        """
        parsed = self._doc_processor.parse_document(file_path, file_type)
        text = parsed["text"]
        doc_hash = parsed["content_hash"]

        chunk_kwargs = {
            "text": text,
            "strategy": "by_semantic",
            "metadata": {
                **(metadata or {}),
                "document_id": document_id,
                "knowledge_base_id": knowledge_base_id,
                "document_hash": doc_hash,
            },
        }
        if parsed.get("sections"):
            chunk_kwargs["sections"] = parsed["sections"]

        chunks = self._doc_processor.chunk_text(**chunk_kwargs)

        existing_chunks = ChunkRegistry.query.filter_by(
            document_id=document_id
        ).all()
        existing_map = {c.chunk_index: c for c in existing_chunks}

        stats = {"added": 0, "modified": 0, "deleted": 0, "unchanged": 0}

        new_chunk_ids = set()

        for chunk in chunks:
            chunk_index = chunk["chunk_index"]
            content_hash = chunk["content_hash"]
            new_chunk_ids.add(chunk_index)

            existing = existing_map.get(chunk_index)

            if existing is None:
                self._index_new_chunk(
                    knowledge_base_id, document_id, chunk, content_hash
                )
                stats["added"] += 1

            elif existing.content_hash != content_hash:
                self._update_existing_chunk(
                    knowledge_base_id, existing, chunk, content_hash
                )
                stats["modified"] += 1

            else:
                if existing.index_status != "indexed":
                    self._ensure_indexed(knowledge_base_id, existing, chunk)
                stats["unchanged"] += 1

        for chunk_index, existing in existing_map.items():
            if chunk_index not in new_chunk_ids:
                self._delete_chunk_index(existing)
                stats["deleted"] += 1

        db.session.commit()

        self._retriever._cache.clear()

        logger.info(
            "Incremental index update for doc_%s: added=%d, modified=%d, deleted=%d, unchanged=%d",
            document_id, stats["added"], stats["modified"], stats["deleted"], stats["unchanged"],
        )

        return stats

    def _index_new_chunk(
        self,
        knowledge_base_id: str,
        document_id: str,
        chunk: Dict[str, Any],
        content_hash: str,
    ) -> None:
        """索引新增分块"""
        registry = ChunkRegistry(
            id=str(uuid.uuid4()),
            document_id=document_id,
            knowledge_base_id=knowledge_base_id,
            chunk_index=chunk["chunk_index"],
            content_hash=content_hash,
            chunk_strategy=chunk.get("metadata", {}).get("chunk_strategy"),
            index_status="pending",
        )
        db.session.add(registry)

        try:
            self._add_to_all_indexes(knowledge_base_id, chunk)
            registry.index_status = "indexed"
            registry.vector_id = chunk["id"]
            registry.bm25_indexed = True
            registry.kg_indexed = True
        except Exception as e:
            registry.index_status = "error"
            logger.error("Failed to index new chunk: %s", str(e))

    def _update_existing_chunk(
        self,
        knowledge_base_id: str,
        registry: ChunkRegistry,
        chunk: Dict[str, Any],
        content_hash: str,
    ) -> None:
        """更新已修改的分块"""
        self._remove_from_all_indexes(knowledge_base_id, registry)

        registry.content_hash = content_hash
        registry.chunk_strategy = chunk.get("metadata", {}).get("chunk_strategy")
        registry.index_status = "pending"

        try:
            self._add_to_all_indexes(knowledge_base_id, chunk)
            registry.index_status = "indexed"
            registry.vector_id = chunk["id"]
            registry.bm25_indexed = True
            registry.kg_indexed = True
        except Exception as e:
            registry.index_status = "error"
            logger.error("Failed to update chunk index: %s", str(e))

    def _ensure_indexed(
        self,
        knowledge_base_id: str,
        registry: ChunkRegistry,
        chunk: Dict[str, Any],
    ) -> None:
        """确保分块已被索引（处理之前失败的情况）"""
        try:
            self._add_to_all_indexes(knowledge_base_id, chunk)
            registry.index_status = "indexed"
            registry.vector_id = chunk["id"]
            registry.bm25_indexed = True
            registry.kg_indexed = True
        except Exception as e:
            registry.index_status = "error"
            logger.error("Failed to ensure chunk indexed: %s", str(e))

    def _delete_chunk_index(self, registry: ChunkRegistry) -> None:
        """删除分块索引"""
        try:
            self._remove_from_all_indexes(registry.knowledge_base_id, registry)
        except Exception as e:
            logger.error("Failed to delete chunk from index: %s", str(e))
        finally:
            db.session.delete(registry)

    def _add_to_all_indexes(
        self, knowledge_base_id: str, chunk: Dict[str, Any]
    ) -> None:
        """将分块添加到所有索引（向量、BM25、知识图谱）"""
        content = chunk.get("content", "")
        embedding = self._embedding_manager.get_embedding(content)

        # 合并元数据：原始元数据 + embedding模型信息
        metadata = dict(chunk.get("metadata", {}))
        model_info = self._embedding_manager.get_current_model_info()
        metadata.update(model_info)

        vector_doc = {
            "id": chunk["id"],
            "embedding": embedding,
            "content": content,
            "metadata": metadata,
        }
        self._vector_store.add_documents(knowledge_base_id, [vector_doc])

        self._bm25_index.add_documents(knowledge_base_id, [chunk])

        self._kg.add_documents(knowledge_base_id, [chunk])

    def _remove_from_all_indexes(
        self, knowledge_base_id: str, registry: ChunkRegistry
    ) -> None:
        """从所有索引中移除分块"""
        if registry.vector_id:
            try:
                self._vector_store.delete_document(knowledge_base_id, registry.vector_id)
            except Exception as e:
                logger.warning("Failed to delete vector: %s", str(e))

    def get_indexing_status(self, document_id: str) -> Dict[str, Any]:
        """获取文档的索引状态"""
        chunks = ChunkRegistry.query.filter_by(document_id=document_id).all()
        if not chunks:
            return {"status": "not_indexed", "total_chunks": 0}

        total = len(chunks)
        indexed = sum(1 for c in chunks if c.index_status == "indexed")
        pending = sum(1 for c in chunks if c.index_status == "pending")
        error = sum(1 for c in chunks if c.index_status == "error")

        if error > 0:
            status = "partial_error"
        elif pending > 0:
            status = "indexing"
        elif indexed == total:
            status = "indexed"
        else:
            status = "unknown"

        return {
            "status": status,
            "total_chunks": total,
            "indexed_chunks": indexed,
            "pending_chunks": pending,
            "error_chunks": error,
            "chunks": [c.to_dict() for c in chunks],
        }

    def get_pending_chunks(self, knowledge_base_id: str, limit: int = 100) -> List[ChunkRegistry]:
        """获取待索引的分块（用于后台任务处理）"""
        return ChunkRegistry.query.filter_by(
            knowledge_base_id=knowledge_base_id,
            index_status="pending",
        ).limit(limit).all()
