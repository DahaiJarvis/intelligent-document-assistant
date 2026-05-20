from typing import Any, Dict, List, Optional

from app.core.retrieval_strategies.base import RetrievalStrategy
from app.utils.logger import logger


class VectorRetrievalStrategy(RetrievalStrategy):
    """向量检索策略 - 基于语义相似度的向量检索"""

    def __init__(self, vector_store=None, embedding_manager=None):
        self._vector_store = vector_store
        self._embedding_manager = embedding_manager

    def retrieve(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        **kwargs,
    ) -> List[Dict[str, Any]]:
        filter_metadata = kwargs.get("filter_metadata")

        try:
            from app.core.tracing import Span
            with Span("strategy.vector.retrieve", attributes={"kb_id": knowledge_base_id}):
                query_embedding = self._embedding_manager.get_embedding(query)
                results = self._vector_store.search(
                    knowledge_base_id, query_embedding, top_k,
                    filter_metadata=filter_metadata,
                )
                if results:
                    for r in results:
                        r["source"] = "vector"
                    return results

                collection_dim = self._vector_store.get_collection_dimension(knowledge_base_id)
                if collection_dim is not None and collection_dim != len(query_embedding):
                    logger.info(
                        "VectorRetrievalStrategy: dimension mismatch collection=%d vs query=%d, re-embedding for kb_%s",
                        collection_dim, len(query_embedding), knowledge_base_id,
                    )
                    original_dim = self._embedding_manager._dimension
                    try:
                        self._embedding_manager._dimension = collection_dim
                        adapted_embedding = self._embedding_manager.get_embedding(query)
                        if len(adapted_embedding) == collection_dim:
                            results = self._vector_store.search(
                                knowledge_base_id, adapted_embedding, top_k,
                                filter_metadata=filter_metadata,
                            )
                            if results:
                                for r in results:
                                    r["source"] = "vector"
                                return results
                    except Exception as adapt_err:
                        logger.warning("VectorRetrievalStrategy dimension adaptation failed: %s", str(adapt_err))
                    finally:
                        self._embedding_manager._dimension = original_dim

                return []
        except Exception as e:
            logger.error("Vector retrieval strategy failed: %s", str(e))
            return []

    def is_available(self) -> bool:
        return self._vector_store is not None and self._embedding_manager is not None

    @property
    def name(self) -> str:
        return "vector"

    @property
    def default_weight(self) -> float:
        return 0.4


class BM25RetrievalStrategy(RetrievalStrategy):
    """BM25检索策略 - 基于关键词匹配的稀疏检索"""

    def __init__(self, bm25_index=None):
        self._bm25_index = bm25_index

    def retrieve(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        **kwargs,
    ) -> List[Dict[str, Any]]:
        filter_metadata = kwargs.get("filter_metadata")

        try:
            from app.core.tracing import Span
            with Span("strategy.bm25.retrieve", attributes={"kb_id": knowledge_base_id}):
                results = self._bm25_index.search(knowledge_base_id, query, top_k, filter_metadata=filter_metadata)
                for r in results:
                    r["source"] = "bm25"
                return results
        except Exception as e:
            logger.error("BM25 retrieval strategy failed: %s", str(e))
            return []

    def is_available(self) -> bool:
        return self._bm25_index is not None

    @property
    def name(self) -> str:
        return "bm25"

    @property
    def default_weight(self) -> float:
        return 0.25


class KGRetrievalStrategy(RetrievalStrategy):
    """知识图谱检索策略 - 基于实体和关系的图谱检索"""

    def __init__(self, knowledge_graph=None):
        self._knowledge_graph = knowledge_graph

    def retrieve(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        **kwargs,
    ) -> List[Dict[str, Any]]:
        filter_metadata = kwargs.get("filter_metadata")

        try:
            from app.core.tracing import Span
            with Span("strategy.kg.retrieve", attributes={"kb_id": knowledge_base_id}):
                results = self._knowledge_graph.search(knowledge_base_id, query, top_k, filter_metadata=filter_metadata)
                for r in results:
                    r["source"] = "kg"
                return results
        except Exception as e:
            logger.error("KG retrieval strategy failed: %s", str(e))
            return []

    def is_available(self) -> bool:
        return self._knowledge_graph is not None

    @property
    def name(self) -> str:
        return "kg"

    @property
    def default_weight(self) -> float:
        return 0.15


class GraphRAGRetrievalStrategy(RetrievalStrategy):
    """GraphRAG社区检索策略 - 基于社区摘要的语义匹配"""

    def __init__(self, graphrag_engine=None):
        self._graphrag_engine = graphrag_engine

    def retrieve(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        **kwargs,
    ) -> List[Dict[str, Any]]:
        if not self._graphrag_engine:
            return []

        filter_metadata = kwargs.get("filter_metadata")

        try:
            from app.core.tracing import Span
            with Span("strategy.graphrag.retrieve", attributes={"kb_id": knowledge_base_id}):
                results = self._graphrag_engine.search(knowledge_base_id, query, top_k, filter_metadata=filter_metadata)
                for r in results:
                    r["source"] = "graphrag"
                return results
        except Exception as e:
            logger.error("GraphRAG retrieval strategy failed: %s", str(e))
            return []

    def is_available(self) -> bool:
        return self._graphrag_engine is not None

    @property
    def name(self) -> str:
        return "graphrag"

    @property
    def default_weight(self) -> float:
        return 0.2
