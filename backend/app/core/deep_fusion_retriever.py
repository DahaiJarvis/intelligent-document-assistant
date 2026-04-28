from typing import Any, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger
from app.utils.cache import LRUCache
from app.core.vector_store import VectorStore
from app.core.bm25_index import BM25Index
from app.core.knowledge_graph import KnowledgeGraph
from app.core.embedding_manager import EmbeddingManager
from app.core.query_rewriter import QueryRewriter
from app.core.result_reranker import ResultReranker


class DeepFusionRetriever(SingletonService):
    """
    深度融合检索器 - 将知识图谱与向量检索深度融合

    创新点：
    1. 三路检索：向量检索 + BM25检索 + 知识图谱检索
    2. RRF融合排序：基于排名的融合策略，无需归一化
    3. 动态权重：根据查询类型自动调整各路检索的权重
    4. 检索缓存：对相同查询缓存检索结果

    RRF核心公式: RRF_score(d) = sum(w_i / (k + rank_i(d)))
    k=60是经验值，防止排名靠前的结果权重过大

    为什么选择RRF而不是加权融合：
    1. 无需归一化：不同检索系统的分数范围不同
    2. 鲁棒性：对异常值不敏感
    3. 简单高效：只需排名信息
    """

    def initialize(self):
        self._vector_store = VectorStore.get_instance()
        self._bm25_index = BM25Index.get_instance()
        self._knowledge_graph = KnowledgeGraph.get_instance()
        self._embedding_manager = EmbeddingManager.get_instance()
        self._query_rewriter = QueryRewriter.get_instance()
        self._result_reranker = ResultReranker.get_instance()
        self._cache = LRUCache(capacity=1024, ttl=180)
        self._rrf_k = 60
        self._enable_rewrite = True
        self._enable_rerank = True
        logger.info("DeepFusionRetriever initialized")

    def configure(self, rrf_k: int = 60) -> None:
        self._rrf_k = rrf_k

    def retrieve(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        use_knowledge_graph: bool = True,
        weights: Optional[Dict[str, float]] = None,
        enable_rewrite: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        深度融合检索 - 查询改写 + 多路检索 + RRF融合排序

        检索流程：
        1. 查询改写：HyDE/查询扩展/查询分解（可选）
        2. 并行执行向量检索、BM25检索、知识图谱检索
        3. 使用RRF公式融合多路检索结果
        4. 根据查询类型动态调整权重
        5. 返回融合排序后的Top-K结果

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回最相关的K个结果
            use_knowledge_graph: 是否启用知识图谱检索
            weights: 自定义权重
            enable_rewrite: 是否启用查询改写

        Returns:
            融合排序后的检索结果列表
        """
        cache_key = f"{knowledge_base_id}:{query}:{top_k}:{use_knowledge_graph}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        if weights is None:
            weights = self._get_dynamic_weights(query)

        search_query = query
        expanded_queries = []

        if enable_rewrite and self._enable_rewrite:
            rewrite_result = self._query_rewriter.rewrite(query)
            search_query = rewrite_result.get("rewritten_query", query)
            expanded_queries = rewrite_result.get("expanded_queries", [])
            logger.debug(
                "Query rewritten: %s -> %s (strategy=%s)",
                query[:50], search_query[:50], rewrite_result.get("strategy"),
            )

        result_lists = []

        vector_results = self._vector_search(knowledge_base_id, search_query, top_k * 2)
        if vector_results:
            result_lists.append(("vector", vector_results, weights.get("vector", 0.5)))

        bm25_results = self._bm25_search(knowledge_base_id, search_query, top_k * 2)
        if bm25_results:
            result_lists.append(("bm25", bm25_results, weights.get("bm25", 0.3)))

        if use_knowledge_graph:
            kg_results = self._kg_search(knowledge_base_id, search_query, top_k * 2)
            if kg_results:
                result_lists.append(("kg", kg_results, weights.get("kg", 0.2)))

        for eq in expanded_queries[:3]:
            eq_vector = self._vector_search(knowledge_base_id, eq, top_k)
            if eq_vector:
                result_lists.append(("vector_expanded", eq_vector, weights.get("vector", 0.5) * 0.5))
            eq_bm25 = self._bm25_search(knowledge_base_id, eq, top_k)
            if eq_bm25:
                result_lists.append(("bm25_expanded", eq_bm25, weights.get("bm25", 0.3) * 0.5))

        if not result_lists:
            return []

        fused_results = self._reciprocal_rank_fusion(result_lists, top_k * 2)

        if self._enable_rerank and fused_results:
            fused_results = self._result_reranker.rerank(
                query=query,
                results=fused_results,
                strategy="auto",
                top_k=top_k,
            )

        self._cache.put(cache_key, fused_results)
        return fused_results

    def _vector_search(
        self, knowledge_base_id: str, query: str, top_k: int
    ) -> List[Dict[str, Any]]:
        try:
            query_embedding = self._embedding_manager.get_embedding(query)
            return self._vector_store.search(knowledge_base_id, query_embedding, top_k)
        except Exception as e:
            logger.error("Vector search failed: %s", str(e))
            return []

    def _bm25_search(
        self, knowledge_base_id: str, query: str, top_k: int
    ) -> List[Dict[str, Any]]:
        try:
            return self._bm25_index.search(knowledge_base_id, query, top_k)
        except Exception as e:
            logger.error("BM25 search failed: %s", str(e))
            return []

    def _kg_search(
        self, knowledge_base_id: str, query: str, top_k: int
    ) -> List[Dict[str, Any]]:
        try:
            return self._knowledge_graph.search(knowledge_base_id, query, top_k)
        except Exception as e:
            logger.error("KG search failed: %s", str(e))
            return []

    def _reciprocal_rank_fusion(
        self,
        result_lists: List[tuple],
        top_k: int,
    ) -> List[Dict[str, Any]]:
        """
        RRF融合排序 - 基于排名的多路检索结果融合

        RRF_score(d) = sum(w_i / (k + rank_i(d)))

        k=60是经验值，来自论文《Reciprocal Rank Fusion outperforms
        Condorcet and individual Rank Learning Methods》

        k值的影响：
        - k越小：排名靠前的结果权重越大（赢家通吃）
        - k越大：排名差异的影响被稀释（民主投票）
        - 通常50-70之间效果差异不大

        Args:
            result_lists: (source_name, results, weight) 列表
            top_k: 返回Top-K结果

        Returns:
            融合排序后的结果列表
        """
        doc_scores: Dict[str, Dict] = {}

        for source_name, results, weight in result_lists:
            for rank, doc in enumerate(results, start=1):
                doc_id = doc["id"]
                rrf_score = weight / (self._rrf_k + rank)

                if doc_id not in doc_scores:
                    doc_scores[doc_id] = {
                        "id": doc_id,
                        "content": doc.get("content", ""),
                        "metadata": doc.get("metadata", {}),
                        "score": 0.0,
                        "sources": [],
                    }
                doc_scores[doc_id]["score"] += rrf_score
                doc_scores[doc_id]["sources"].append(source_name)

        sorted_results = sorted(
            doc_scores.values(), key=lambda x: x["score"], reverse=True
        )

        return sorted_results[:top_k]

    @staticmethod
    def _get_dynamic_weights(query: str) -> Dict[str, float]:
        """
        动态权重调整 - 根据查询类型自动调整各路检索权重

        精确查询（ID、日期、专有名词）：提高BM25权重
        语义查询（概念、方法、描述）：提高向量权重
        混合查询：使用默认平衡参数
        """
        import re

        precise_patterns = [
            r"\d{4}[-/]\d{2}[-/]\d{2}",
            r"[A-Z]{2,}-\d+",
            r"编号|序号|ID|代码",
        ]

        is_precise = any(re.search(p, query) for p in precise_patterns)

        if is_precise:
            return {"vector": 0.3, "bm25": 0.5, "kg": 0.2}
        elif len(query) > 20:
            return {"vector": 0.6, "bm25": 0.2, "kg": 0.2}
        else:
            return {"vector": 0.5, "bm25": 0.3, "kg": 0.2}

    def build_index(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        构建所有检索索引（向量、BM25、知识图谱）

        Args:
            knowledge_base_id: 知识库ID
            documents: 文档列表

        Returns:
            各索引的构建统计信息
        """
        stats = {}

        vector_docs = []
        for doc in documents:
            embedding = self._embedding_manager.get_embedding(doc.get("content", ""))
            vector_docs.append({
                "id": doc["id"],
                "embedding": embedding,
                "content": doc.get("content", ""),
                "metadata": doc.get("metadata", {}),
            })

        added = self._vector_store.add_documents(knowledge_base_id, vector_docs)
        stats["vector_docs"] = added

        self._bm25_index.build_index(knowledge_base_id, documents)
        stats["bm25_docs"] = len(documents)

        kg_stats = self._knowledge_graph.build_graph(knowledge_base_id, documents)
        stats["knowledge_graph"] = kg_stats

        self._cache.clear()

        logger.info("Built all indexes for kb_%s: %s", knowledge_base_id, stats)
        return stats
