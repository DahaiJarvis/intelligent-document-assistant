"""
向量存储模块

本模块管理向量索引的创建、更新和检索，支持Milvus/ChromaDB双引擎。

核心职责：
1. 向量索引的创建、更新和删除
2. 基于余弦相似度的向量检索
3. 元数据过滤和分页查询
4. 持久化存储支持
5. Milvus/ChromaDB双引擎自动切换

引擎策略：
- 优先使用Milvus（高性能分布式向量数据库，支持百万级向量）
- ChromaDB作为轻量级降级方案（无需额外部署）
- Milvus不可用时自动降级为ChromaDB

设计模式：单例模式，全局共享向量存储实例
"""

import json
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger
from app.utils.cache import LRUCache


class VectorStore(SingletonService):
    """
    向量存储 - 支持Milvus/ChromaDB双引擎的向量索引管理

    核心职责：
    1. 向量索引的创建、更新和删除
    2. 基于余弦相似度的向量检索
    3. 元数据过滤和分页查询
    4. 持久化存储支持
    5. Milvus/ChromaDB双引擎自动切换

    M1.3升级内容：
    - Milvus向量库集成：支持百万级向量检索，延迟<100ms
    - 自动降级：Milvus不可用时自动降级为ChromaDB
    - 引擎状态查询：支持查询当前使用的向量引擎

    设计考量：
    - 优先使用Milvus（高性能分布式向量数据库）
    - ChromaDB作为轻量级降级方案
    - 每个知识库对应一个独立的Collection
    - 支持增量添加和删除文档向量
    """

    _MAX_CACHED_COLLECTIONS = 50

    def initialize(self):
        self._persist_dir = "data/chroma_db"
        self._client = None
        self._collections: OrderedDict[str, Any] = OrderedDict()
        self._lock = threading.RLock()

        self._milvus_adapter = None
        self._use_milvus = False
        self._embedding_dimension = self._detect_embedding_dimension()
        self._init_milvus()

        logger.info(
            "VectorStore initialized (engine=%s, dimension=%d)",
            "milvus" if self._use_milvus else "chromadb",
            self._embedding_dimension,
        )

    @staticmethod
    def _detect_embedding_dimension() -> int:
        """从EmbeddingManager获取实际向量维度，确保与模型输出一致"""
        try:
            from app.core.embedding_manager import EmbeddingManager
            em = EmbeddingManager.get_instance()
            return em.dimension
        except Exception:
            try:
                from flask import current_app
                return current_app.config.get("EMBEDDING_DIMENSION", 1024)
            except RuntimeError:
                return 1024

    def _init_milvus(self) -> None:
        """初始化Milvus适配器，失败时降级为ChromaDB"""
        try:
            from app.core.milvus_store import MilvusAdapter

            self._milvus_adapter = MilvusAdapter()

            host = os.environ.get("MILVUS_HOST", "localhost")
            port = int(os.environ.get("MILVUS_PORT", "19530"))
            user = os.environ.get("MILVUS_USER", "")
            password = os.environ.get("MILVUS_PASSWORD", "")
            db_name = os.environ.get("MILVUS_DB", "default")

            if self._milvus_adapter.initialize(host, port, user, password, db_name):
                self._use_milvus = True
            else:
                self._use_milvus = False
                self._milvus_adapter = None
        except Exception as e:
            logger.warning("Milvus init failed: %s, using ChromaDB", str(e))
            self._use_milvus = False
            self._milvus_adapter = None

    def configure(self, persist_dir: str = "data/chroma_db") -> None:
        self._persist_dir = persist_dir

    def _get_client(self):
        if self._client is not None:
            return self._client
        try:
            import chromadb
            os.makedirs(self._persist_dir, exist_ok=True)
            self._client = chromadb.PersistentClient(path=self._persist_dir)
        except ImportError:
            logger.warning("ChromaDB not installed, using in-memory mock")
            self._client = MockChromaClient()
        return self._client

    def get_or_create_collection(self, knowledge_base_id: str) -> Any:
        with self._lock:
            if knowledge_base_id in self._collections:
                self._collections.move_to_end(knowledge_base_id)
                return self._collections[knowledge_base_id]
            client = self._get_client()
            collection = client.get_or_create_collection(
                name=f"kb_{knowledge_base_id}",
                metadata={"hnsw:space": "cosine"},
            )
            self._collections[knowledge_base_id] = collection
            self._evict_if_needed()
            return collection

    def add_documents(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
    ) -> int:
        """
        向向量存储中添加文档

        优先使用Milvus，不可用时降级为ChromaDB。

        Args:
            knowledge_base_id: 知识库ID
            documents: 文档列表，每个包含id、embedding、content、metadata

        Returns:
            成功添加的文档数量
        """
        if not documents:
            return 0

        if self._use_milvus and self._milvus_adapter:
            collection_name = f"kb_{knowledge_base_id}"
            if documents and documents[0].get("embedding"):
                dim = len(documents[0]["embedding"])
                self._milvus_adapter.create_collection(collection_name, dim)
            count = self._milvus_adapter.add_documents(collection_name, documents)
            if count > 0:
                return count
            logger.warning("Milvus add_documents failed, falling back to ChromaDB")

        collection = self.get_or_create_collection(knowledge_base_id)

        ids = [doc["id"] for doc in documents]
        embeddings = [doc["embedding"] for doc in documents]
        contents = [doc["content"] for doc in documents]
        metadatas = [doc.get("metadata", {}) for doc in documents]

        for meta in metadatas:
            for key, value in list(meta.items()):
                if not isinstance(value, (str, int, float, bool)):
                    meta[key] = str(value)

        try:
            collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=contents,
                metadatas=metadatas,
            )
            logger.info("Added %d documents to kb_%s", len(ids), knowledge_base_id)
            return len(ids)
        except Exception as e:
            logger.error("Failed to add documents: %s", str(e))
            return 0

    def delete_documents(self, knowledge_base_id: str, document_ids: List[str]) -> bool:
        """从向量存储中删除指定文档

        优先使用Milvus，不可用时降级为ChromaDB。

        Args:
            knowledge_base_id: 知识库ID
            document_ids: 待删除的文档ID列表

        Returns:
            删除成功返回True，失败返回False
        """
        if not document_ids:
            return True

        if self._use_milvus and self._milvus_adapter:
            collection_name = f"kb_{knowledge_base_id}"
            if self._milvus_adapter.delete_documents(collection_name, document_ids):
                return True
            logger.warning("Milvus delete_documents failed, falling back to ChromaDB")

        try:

            collection = self.get_or_create_collection(knowledge_base_id)
            collection.delete(ids=document_ids)
            logger.info("Deleted %d documents from kb_%s", len(document_ids), knowledge_base_id)
            return True
        except Exception as e:
            logger.error("Failed to delete documents: %s", str(e))
            return False

    def search(
        self,
        knowledge_base_id: str = "",
        query_embedding: Optional[List[float]] = None,
        top_k: int = 5,
        filter_metadata: Optional[Dict] = None,
        document_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        向量检索 - 基于余弦相似度查找最相关的文档

        优先使用Milvus，不可用时降级为ChromaDB。

        Args:
            knowledge_base_id: 知识库ID
            query_embedding: 查询文本的向量表示
            top_k: 返回最相关的K个结果
            filter_metadata: 元数据过滤条件

        Returns:
            检索结果列表，包含id、content、metadata、score
        """
        if self._use_milvus and self._milvus_adapter:
            collection_name = f"kb_{knowledge_base_id}"
            filter_expr = None
            conditions = []
            if knowledge_base_id:
                conditions.append(f'metadata["knowledge_base_id"] == "{knowledge_base_id}"')
            if filter_metadata:
                for k, v in filter_metadata.items():
                    if isinstance(v, dict) and "$in" in v:
                        values = v["$in"]
                        in_parts = ", ".join(f'"{val}"' if isinstance(val, str) else str(val) for val in values)
                        conditions.append(f'metadata["{k}"] in [{in_parts}]')
                    elif isinstance(v, str):
                        conditions.append(f'metadata["{k}"] == "{v}"')
                    elif isinstance(v, (int, float, bool)):
                        conditions.append(f'metadata["{k}"] == {v}')
            if document_ids:
                in_parts = ", ".join(f'"{did}"' for did in document_ids)
                conditions.append(f'metadata["document_id"] in [{in_parts}]')
            if conditions:
                filter_expr = " and ".join(conditions)

            results = self._milvus_adapter.search(
                collection_name, query_embedding, top_k, filter_expr,
            )
            if results:
                for r in results:
                    r["source"] = "vector"
                return results
            logger.warning("Milvus search failed, falling back to ChromaDB")

        if not knowledge_base_id:
            return []

        if not query_embedding:
            return []

        try:
            collection = self.get_or_create_collection(knowledge_base_id)
            kwargs = {
                "query_embeddings": [query_embedding],
                "n_results": top_k,
            }
            if filter_metadata:
                chroma_where = self._convert_to_chroma_where(filter_metadata)
                if chroma_where:
                    kwargs["where"] = chroma_where

            results = collection.query(**kwargs)

            search_results = []
            if results and results["ids"] and results["ids"][0]:
                for i, doc_id in enumerate(results["ids"][0]):
                    score = max(0.0, (2.0 - results["distances"][0][i]) / 2.0) if results["distances"] else 0.0
                    search_results.append({
                        "id": doc_id,
                        "content": results["documents"][0][i] if results["documents"] else "",
                        "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                        "score": score,
                        "source": "vector",
                    })

            return search_results

        except Exception as e:
            logger.error("Vector search failed: %s", str(e))
            return []

    @staticmethod
    def _convert_to_chroma_where(filter_metadata: Dict) -> Optional[Dict]:
        """
        将内部filter_metadata格式转换为ChromaDB where语法

        内部格式:
        - {"document_id": "xxx"} -> ChromaDB: {"document_id": "xxx"}
        - {"document_id": {"$in": ["id1", "id2"]}} -> ChromaDB: {"$or": [{"document_id": "id1"}, {"document_id": "id2"}]}

        ChromaDB where语法:
        - 简单相等: {"key": "value"} 或 {"key": {"$eq": "value"}}
        - 逻辑或: {"$or": [condition1, condition2]}
        - 不支持$in操作符，需转换为$or
        """
        if not filter_metadata:
            return None

        conditions = []
        for key, value in filter_metadata.items():
            if isinstance(value, dict) and "$in" in value:
                for v in value["$in"]:
                    conditions.append({key: v})
            elif isinstance(value, (str, int, float, bool)):
                conditions.append({key: value})

        if not conditions:
            return None

        if len(conditions) == 1:
            return conditions[0]

        return {"$or": conditions}

    def delete_collection(self, knowledge_base_id: str) -> bool:
        """删除知识库的整个向量集合（含所有文档向量）

        优先使用Milvus，不可用时降级为ChromaDB。
        """
        if self._use_milvus and self._milvus_adapter:
            collection_name = f"kb_{knowledge_base_id}"
            if self._milvus_adapter.delete_collection(collection_name):
                self._collections.pop(knowledge_base_id, None)
                return True
            logger.warning("Milvus delete_collection failed, falling back to ChromaDB")

        try:
            client = self._get_client()
            client.delete_collection(name=f"kb_{knowledge_base_id}")
            self._collections.pop(knowledge_base_id, None)
            return True
        except Exception as e:
            logger.error("Failed to delete collection: %s", str(e))
            return False

    def get_documents_by_ids(
        self,
        knowledge_base_id: str,
        doc_ids: List[str],
    ) -> List[Dict[str, Any]]:
        """
        根据文档ID列表直接获取文档内容（不进行向量检索）

        用于兜底场景：当向量检索和BM25检索均未返回结果时，
        通过ID直接从向量存储中获取文档chunk内容。

        Args:
            knowledge_base_id: 知识库ID
            doc_ids: 文档ID列表（chunk级别的ID）

        Returns:
            文档内容列表，每个包含id、content、metadata
        """
        if not doc_ids:
            return []

        if self._use_milvus and self._milvus_adapter:
            try:
                collection_name = f"kb_{knowledge_base_id}"
                results = self._milvus_adapter.get_by_ids(collection_name, doc_ids)
                if results:
                    return results
            except Exception as e:
                logger.warning("Milvus get_by_ids failed, falling back to ChromaDB: %s", str(e))

        try:
            collection = self.get_or_create_collection(knowledge_base_id)
            results = collection.get(ids=doc_ids, include=["documents", "metadatas"])

            doc_list = []
            if results and results["ids"]:
                for i, doc_id in enumerate(results["ids"]):
                    doc_list.append({
                        "id": doc_id,
                        "content": results["documents"][i] if results["documents"] else "",
                        "metadata": results["metadatas"][i] if results["metadatas"] else {},
                    })
            return doc_list
        except Exception as e:
            logger.error("Failed to get documents by IDs: %s", str(e))
            return []

    def get_collection_count(self, knowledge_base_id: str) -> int:
        """获取知识库向量集合中的文档数量

        优先使用Milvus，不可用时降级为ChromaDB。
        """
        if self._use_milvus and self._milvus_adapter:
            collection_name = f"kb_{knowledge_base_id}"
            count = self._milvus_adapter.get_collection_count(collection_name)
            if count > 0:
                return count

        try:
            collection = self.get_or_create_collection(knowledge_base_id)
            return collection.count()
        except Exception:
            return 0

    def get_engine_info(self) -> Dict[str, Any]:
        """获取当前向量引擎信息"""
        return {
            "engine": "milvus" if self._use_milvus else "chromadb",
            "milvus_available": self._use_milvus,
            "milvus_host": os.environ.get("MILVUS_HOST", "localhost"),
            "milvus_port": int(os.environ.get("MILVUS_PORT", "19530")),
        }

    def _evict_if_needed(self) -> None:
        """当缓存集合数量超过上限时，淘汰最久未访问的集合引用"""
        while len(self._collections) > self._MAX_CACHED_COLLECTIONS:
            evicted_key, _ = self._collections.popitem(last=False)
            logger.info("Evicted ChromaDB collection ref for kb_%s (LRU)", evicted_key)

    def shutdown(self) -> None:
        """关闭向量存储服务，释放内存缓存"""
        with self._lock:
            count = len(self._collections)
            self._collections.clear()
            self._client = None
        logger.info("VectorStore shutdown, released %d cached collections", count)


class MockChromaClient:
    def get_or_create_collection(self, name, metadata=None):
        return MockCollection(name)

    def delete_collection(self, name):
        pass


class MockCollection:
    def __init__(self, name):
        self.name = name
        self._data = {}

    def upsert(self, ids, embeddings, documents, metadatas=None):
        for i, doc_id in enumerate(ids):
            self._data[doc_id] = {
                "id": doc_id,
                "embedding": embeddings[i] if i < len(embeddings) else [],
                "document": documents[i] if i < len(documents) else "",
                "metadata": metadatas[i] if metadatas and i < len(metadatas) else {},
            }

    def delete(self, ids):
        for doc_id in ids:
            self._data.pop(doc_id, None)

    def query(self, query_embeddings, n_results=5, where=None):
        import random
        all_docs = list(self._data.values())
        if not all_docs:
            return {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}

        sampled = random.sample(all_docs, min(n_results, len(all_docs)))
        return {
            "ids": [[d["id"] for d in sampled]],
            "documents": [[d["document"] for d in sampled]],
            "metadatas": [[d["metadata"] for d in sampled]],
            "distances": [[random.random() for _ in sampled]],
        }

    def count(self):
        return len(self._data)


class VectorStoreLRUMixin:
    """VectorStore的LRU淘汰辅助方法"""

    @staticmethod
    def evict_collections(collections: OrderedDict, max_size: int) -> None:
        while len(collections) > max_size:
            evicted_key, _ = collections.popitem(last=False)
            logger.info("Evicted ChromaDB collection for kb_%s (LRU)", evicted_key)
