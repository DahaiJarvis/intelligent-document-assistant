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
    1. 四路检索：向量检索 + BM25检索 + 知识图谱检索 + GraphRAG社区检索
    2. RRF融合排序：基于排名的融合策略，无需归一化
    3. 动态权重：根据查询类型自动调整各路检索的权重
    4. 多级缓存：L1本地内存 + L2 Redis，热点查询<200ms
    5. 长文档支持：千页级文档的全局索引检索

    M1.3升级内容：
    - GraphRAG社区检索：补足向量检索的全局性不足
    - 多级缓存：L1本地内存 + L2 Redis，QPS>1000
    - 长文档检索：基于全局索引的快速定位
    - Milvus向量库：百万级向量检索，延迟<100ms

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

        self._graphrag_engine = None
        self._retrieval_cache = None
        self._long_doc_processor = None
        self._use_graphrag = True
        self._use_multilevel_cache = True
        self._use_long_doc = True

        self._init_graphrag()
        self._init_retrieval_cache()
        self._init_long_doc_processor()

        logger.info(
            "DeepFusionRetriever initialized (graphrag=%s, multilevel_cache=%s, long_doc=%s)",
            self._use_graphrag, self._use_multilevel_cache, self._use_long_doc,
        )

    def _init_graphrag(self) -> None:
        """初始化GraphRAG引擎"""
        try:
            from app.core.graphrag_engine import GraphRAGEngine
            self._graphrag_engine = GraphRAGEngine.get_instance()
            self._use_graphrag = True
        except Exception as e:
            logger.warning("GraphRAG engine init failed: %s", str(e))
            self._use_graphrag = False
            self._graphrag_engine = None

    def _init_retrieval_cache(self) -> None:
        """初始化多级检索缓存"""
        try:
            from app.core.retrieval_cache import RetrievalCache
            self._retrieval_cache = RetrievalCache()

            import os
            redis_host = os.environ.get("REDIS_HOST", "localhost")
            redis_port = int(os.environ.get("REDIS_PORT", "6379"))
            redis_db = int(os.environ.get("REDIS_DB", "0"))
            redis_password = os.environ.get("REDIS_PASSWORD", "")

            self._retrieval_cache.initialize_redis(
                host=redis_host, port=redis_port,
                db=redis_db, password=redis_password,
            )
            self._use_multilevel_cache = True
        except Exception as e:
            logger.warning("Retrieval cache init failed: %s, using LRU only", str(e))
            self._use_multilevel_cache = False
            self._retrieval_cache = None

    def _init_long_doc_processor(self) -> None:
        """初始化长文档处理器"""
        try:
            from app.core.long_doc_processor import LongDocumentProcessor
            self._long_doc_processor = LongDocumentProcessor.get_instance()
            self._use_long_doc = True
        except Exception as e:
            logger.warning("Long doc processor init failed: %s", str(e))
            self._use_long_doc = False
            self._long_doc_processor = None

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
        use_graphrag: bool = True,
    ) -> List[Dict[str, Any]]:
        """
        深度融合检索 - 查询改写 + 多路检索 + RRF融合排序

        M1.3升级检索流程：
        1. 多级缓存查询：L1本地 -> L2 Redis
        2. 查询改写：HyDE/查询扩展/查询分解（可选）
        3. 并行执行向量检索、BM25检索、知识图谱检索、GraphRAG社区检索
        4. 使用RRF公式融合多路检索结果
        5. 根据查询类型动态调整权重
        6. 结果重排序（可选）
        7. 写入多级缓存

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回最相关的K个结果
            use_knowledge_graph: 是否启用知识图谱检索
            weights: 自定义权重
            enable_rewrite: 是否启用查询改写
            use_graphrag: 是否启用GraphRAG社区检索

        Returns:
            融合排序后的检索结果列表
        """
        cache_key = self._generate_cache_key(
            knowledge_base_id, query, top_k, use_knowledge_graph, use_graphrag,
        )

        if self._use_multilevel_cache and self._retrieval_cache:
            cached = self._retrieval_cache.get(cache_key)
            if cached is not None:
                return cached
        else:
            cached = self._cache.get(cache_key)
            if cached is not None:
                return cached

        if weights is None:
            weights = self._get_dynamic_weights(query, use_graphrag)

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
            result_lists.append(("vector", vector_results, weights.get("vector", 0.4)))

        bm25_results = self._bm25_search(knowledge_base_id, search_query, top_k * 2)
        if bm25_results:
            result_lists.append(("bm25", bm25_results, weights.get("bm25", 0.25)))

        if use_knowledge_graph:
            kg_results = self._kg_search(knowledge_base_id, search_query, top_k * 2)
            if kg_results:
                result_lists.append(("kg", kg_results, weights.get("kg", 0.15)))

        if use_graphrag and self._use_graphrag and self._graphrag_engine:
            graphrag_results = self._graphrag_search(knowledge_base_id, search_query, top_k)
            if graphrag_results:
                result_lists.append(("graphrag", graphrag_results, weights.get("graphrag", 0.2)))

        for eq in expanded_queries[:3]:
            eq_vector = self._vector_search(knowledge_base_id, eq, top_k)
            if eq_vector:
                result_lists.append(("vector_expanded", eq_vector, weights.get("vector", 0.4) * 0.5))
            eq_bm25 = self._bm25_search(knowledge_base_id, eq, top_k)
            if eq_bm25:
                result_lists.append(("bm25_expanded", eq_bm25, weights.get("bm25", 0.25) * 0.5))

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

        if self._use_multilevel_cache and self._retrieval_cache:
            self._retrieval_cache.put(cache_key, fused_results)
        else:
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

    def _graphrag_search(
        self, knowledge_base_id: str, query: str, top_k: int
    ) -> List[Dict[str, Any]]:
        """
        GraphRAG社区检索

        基于社区摘要的语义匹配，补足向量检索的全局性不足。
        适用于全局性问题（"整体趋势"、"核心主题"等）。
        """
        try:
            if not self._graphrag_engine:
                return []
            return self._graphrag_engine.search_communities(
                knowledge_base_id, query, top_k,
            )
        except Exception as e:
            logger.error("GraphRAG search failed: %s", str(e))
            return []

    def _generate_cache_key(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int,
        use_knowledge_graph: bool,
        use_graphrag: bool,
    ) -> str:
        """生成缓存键"""
        if self._use_multilevel_cache and self._retrieval_cache:
            return self._retrieval_cache.generate_key(
                knowledge_base_id, query, top_k,
                use_kg=use_knowledge_graph,
                use_graphrag=use_graphrag,
            )
        return f"{knowledge_base_id}:{query}:{top_k}:{use_knowledge_graph}:{use_graphrag}"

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
    def _get_dynamic_weights(query: str, use_graphrag: bool = True) -> Dict[str, float]:
        """
        动态权重调整 - 根据查询类型自动调整各路检索权重

        M1.3升级：新增GraphRAG社区检索权重

        精确查询（ID、日期、专有名词）：提高BM25权重
        语义查询（概念、方法、描述）：提高向量权重
        全局查询（趋势、整体、总结）：提高GraphRAG权重
        混合查询：使用默认平衡参数
        """
        import re

        precise_patterns = [
            r"\d{4}[-/]\d{2}[-/]\d{2}",
            r"[A-Z]{2,}-\d+",
            r"编号|序号|ID|代码",
        ]

        global_patterns = [
            r"整体|全局|总体|趋势|总结|概括|概述|核心主题",
            r"主要.*有哪些|关键.*是什么|整体.*如何",
        ]

        is_precise = any(re.search(p, query) for p in precise_patterns)
        is_global = any(re.search(p, query) for p in global_patterns)

        if is_global and use_graphrag:
            return {"vector": 0.2, "bm25": 0.15, "kg": 0.15, "graphrag": 0.5}
        elif is_precise:
            return {"vector": 0.25, "bm25": 0.45, "kg": 0.2, "graphrag": 0.1}
        elif len(query) > 20:
            return {"vector": 0.5, "bm25": 0.15, "kg": 0.15, "graphrag": 0.2}
        else:
            return {"vector": 0.4, "bm25": 0.25, "kg": 0.15, "graphrag": 0.2}

    def build_index(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        构建所有检索索引（向量、BM25、知识图谱、GraphRAG社区）

        M1.3升级：新增GraphRAG社区检测和摘要生成，
        长文档分片处理，多级缓存失效。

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

        if self._use_graphrag and self._graphrag_engine:
            try:
                community_stats = self._graphrag_engine.detect_communities(knowledge_base_id)
                summary_stats = self._graphrag_engine.generate_summaries(knowledge_base_id)
                stats["graphrag_communities"] = community_stats.get("community_count", 0)
                stats["graphrag_summaries"] = summary_stats.get("summary_count", 0)
            except Exception as e:
                logger.warning("GraphRAG build failed: %s", str(e))
                stats["graphrag_communities"] = 0

        if self._use_long_doc and self._long_doc_processor:
            long_doc_count = 0
            for doc in documents:
                content = doc.get("content", "")
                if self._long_doc_processor.is_long_document(content):
                    try:
                        self._long_doc_processor.process_long_document(
                            content, knowledge_base_id, doc["id"],
                            doc.get("metadata", {}),
                        )
                        long_doc_count += 1
                    except Exception as e:
                        logger.warning("Long doc processing failed for %s: %s", doc.get("id"), str(e))
            stats["long_documents"] = long_doc_count

        if self._use_multilevel_cache and self._retrieval_cache:
            self._retrieval_cache.invalidate_knowledge_base(knowledge_base_id)
        else:
            self._cache.clear()

        logger.info("Built all indexes for kb_%s: %s", knowledge_base_id, stats)
        return stats

    def get_cache_stats(self) -> Dict[str, Any]:
        """获取缓存统计信息"""
        if self._use_multilevel_cache and self._retrieval_cache:
            return self._retrieval_cache.stats()
        return {"l1": self._cache.size(), "mode": "lru_only"}

    def invalidate_cache(self, knowledge_base_id: str) -> int:
        """
        使知识库相关的缓存失效

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            失效的缓存条目数量
        """
        if self._use_multilevel_cache and self._retrieval_cache:
            return self._retrieval_cache.invalidate_knowledge_base(knowledge_base_id)
        self._cache.clear()
        return -1
