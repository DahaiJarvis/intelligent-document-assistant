import json
import os
import threading
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger
from app.utils.cache import LRUCache


class VectorStore(SingletonService):
    """
    向量存储 - 基于ChromaDB的向量索引管理

    核心职责：
    1. 向量索引的创建、更新和删除
    2. 基于余弦相似度的向量检索
    3. 元数据过滤和分页查询
    4. 持久化存储支持

    设计考量：
    - ChromaDB轻量级、开源、支持本地部署
    - 每个知识库对应一个独立的Collection
    - 支持增量添加和删除文档向量
    """

    def initialize(self):
        self._persist_dir = "data/chroma_db"
        self._client = None
        self._collections: Dict[str, Any] = {}
        self._lock = threading.RLock()
        logger.info("VectorStore initialized")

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
                return self._collections[knowledge_base_id]
            client = self._get_client()
            collection = client.get_or_create_collection(
                name=f"kb_{knowledge_base_id}",
                metadata={"hnsw:space": "cosine"},
            )
            self._collections[knowledge_base_id] = collection
            return collection

    def add_documents(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
    ) -> int:
        """
        向向量存储中添加文档

        Args:
            knowledge_base_id: 知识库ID
            documents: 文档列表，每个包含id、embedding、content、metadata

        Returns:
            成功添加的文档数量
        """
        if not documents:
            return 0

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

        Args:
            knowledge_base_id: 知识库ID
            document_ids: 待删除的文档ID列表

        Returns:
            删除成功返回True，失败返回False
        """
        if not document_ids:
            return True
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
        knowledge_base_id: str,
        query_embedding: List[float],
        top_k: int = 5,
        filter_metadata: Optional[Dict] = None,
    ) -> List[Dict[str, Any]]:
        """
        向量检索 - 基于余弦相似度查找最相关的文档

        Args:
            knowledge_base_id: 知识库ID
            query_embedding: 查询文本的向量表示
            top_k: 返回最相关的K个结果
            filter_metadata: 元数据过滤条件

        Returns:
            检索结果列表，包含id、content、metadata、score
        """
        try:
            collection = self.get_or_create_collection(knowledge_base_id)
            kwargs = {
                "query_embeddings": [query_embedding],
                "n_results": top_k,
            }
            if filter_metadata:
                kwargs["where"] = filter_metadata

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

    def delete_collection(self, knowledge_base_id: str) -> bool:
        """删除知识库的整个向量集合（含所有文档向量）"""
        try:
            client = self._get_client()
            client.delete_collection(name=f"kb_{knowledge_base_id}")
            self._collections.pop(knowledge_base_id, None)
            return True
        except Exception as e:
            logger.error("Failed to delete collection: %s", str(e))
            return False

    def get_collection_count(self, knowledge_base_id: str) -> int:
        """获取知识库向量集合中的文档数量"""
        try:
            collection = self.get_or_create_collection(knowledge_base_id)
            return collection.count()
        except Exception:
            return 0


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
