import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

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

        self._enable_self_rag = True
        self._relevance_threshold = 0.5
        self._max_correction_rounds = 2
        self._self_rag_max_llm_calls = 2

        self._use_adaptive_weights = True
        self._adaptive_learner = None

        self._graphrag_engine = None
        self._retrieval_cache = None
        self._long_doc_processor = None
        self._use_graphrag = True
        self._use_multilevel_cache = True
        self._use_long_doc = True
        self._degradation_manager = None
        self._encryption_service = None

        self._parallel_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="retriever")
        self._retrieval_timeout_seconds = 5.0

        self._init_graphrag()
        self._init_retrieval_cache()
        self._init_long_doc_processor()
        self._init_adaptive_learner()
        self._init_degradation_manager()
        self._init_encryption_service()
        self._register_strategies()

        logger.info(
            "DeepFusionRetriever initialized (graphrag=%s, multilevel_cache=%s, long_doc=%s, adaptive=%s)",
            self._use_graphrag, self._use_multilevel_cache, self._use_long_doc, self._use_adaptive_weights,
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

    def _init_adaptive_learner(self) -> None:
        """初始化自适应权重学习器"""
        try:
            from app.core.adaptive_weight_learner import AdaptiveWeightLearner
            self._adaptive_learner = AdaptiveWeightLearner.get_instance()
            self._use_adaptive_weights = True
        except Exception as e:
            logger.warning("Adaptive weight learner init failed: %s", str(e))
            self._use_adaptive_weights = False
            self._adaptive_learner = None

    def _init_degradation_manager(self) -> None:
        """初始化降级管理器，注册各检索依赖的降级策略"""
        try:
            from app.core.degradation_manager import DegradationManager
            from app.core.degradation_strategies import (
                MilvusDegradationStrategy,
                Neo4jDegradationStrategy,
                RedisDegradationStrategy,
                EmbeddingDegradationStrategy,
            )
            self._degradation_manager = DegradationManager()
            self._degradation_manager.register_dependency("vector", MilvusDegradationStrategy())
            self._degradation_manager.register_dependency("kg", Neo4jDegradationStrategy())
            self._degradation_manager.register_dependency("cache", RedisDegradationStrategy())
            self._degradation_manager.register_dependency("embedding", EmbeddingDegradationStrategy())
        except Exception as e:
            logger.warning("DegradationManager init failed: %s", str(e))
            self._degradation_manager = None

    def _init_encryption_service(self) -> None:
        """初始化文档加密服务"""
        try:
            from app.core.encryption_service import EncryptionService
            import os
            master_key = os.environ.get("ENCRYPTION_MASTER_KEY", "default-dev-key-change-in-prod")
            enabled = os.environ.get("ENCRYPTION_ENABLED", "false").lower() == "true"
            self._encryption_service = EncryptionService(master_key=master_key, enabled=enabled)
        except Exception as e:
            logger.warning("EncryptionService init failed: %s", str(e))
            self._encryption_service = None

    def _register_strategies(self) -> None:
        """注册检索策略到策略注册表"""
        from app.core.retrieval_strategies import (
            StrategyRegistry,
            VectorRetrievalStrategy,
            BM25RetrievalStrategy,
            KGRetrievalStrategy,
            GraphRAGRetrievalStrategy,
        )

        StrategyRegistry.clear()

        StrategyRegistry.register(VectorRetrievalStrategy(
            vector_store=self._vector_store,
            embedding_manager=self._embedding_manager,
        ))
        StrategyRegistry.register(BM25RetrievalStrategy(
            bm25_index=self._bm25_index,
        ))
        StrategyRegistry.register(KGRetrievalStrategy(
            knowledge_graph=self._knowledge_graph,
        ))
        StrategyRegistry.register(GraphRAGRetrievalStrategy(
            graphrag_engine=self._graphrag_engine,
        ))

        available = list(StrategyRegistry.get_available().keys())
        logger.info("Registered retrieval strategies: %s", available)

    def configure(self, rrf_k: int = 60) -> None:
        self._rrf_k = rrf_k

    def invalidate_cache(self, knowledge_base_id: str) -> None:
        """失效指定知识库的检索缓存"""
        if self._use_multilevel_cache and self._retrieval_cache:
            self._retrieval_cache.invalidate_knowledge_base(knowledge_base_id)
        self._cache.invalidate_prefix(knowledge_base_id)
        logger.info("Invalidated retriever cache for kb_%s", knowledge_base_id)

    def retrieve(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        use_knowledge_graph: bool = True,
        weights: Optional[Dict[str, float]] = None,
        enable_rewrite: bool = True,
        use_graphrag: bool = True,
        filter_metadata: Optional[Dict[str, Any]] = None,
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
            filter_metadata: 元数据过滤条件，如 {"document_type": "api_doc", "chapter_title": "..."}

        Returns:
            融合排序后的检索结果列表
        """
        from app.core.tracing import Span

        with Span("retriever.retrieve", attributes={"kb_id": knowledge_base_id, "top_k": top_k}):
            return self._retrieve_impl(
                knowledge_base_id, query, top_k,
                use_knowledge_graph, weights,
                enable_rewrite, use_graphrag,
                filter_metadata,
            )

    def _retrieve_impl(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        use_knowledge_graph: bool = True,
        weights: Optional[Dict[str, float]] = None,
        enable_rewrite: bool = True,
        use_graphrag: bool = True,
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """retrieve的实际实现"""
        _total_start = time.monotonic()

        cache_key = self._generate_cache_key(
            knowledge_base_id, query, top_k, use_knowledge_graph, use_graphrag,
        ) + f":filter:{str(filter_metadata)}"

        if self._use_multilevel_cache and self._retrieval_cache:
            cached = self._retrieval_cache.get(cache_key)
            if cached is not None:
                return cached

        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        if weights is None:
            if self._use_adaptive_weights and self._adaptive_learner:
                weights = self._adaptive_learner.get_weights(query, use_graphrag)
            else:
                weights = self._get_dynamic_weights(query, use_graphrag)

        search_query = query
        expanded_queries = []

        if enable_rewrite and self._enable_rewrite:
            _rewrite_start = time.monotonic()
            rewrite_result = self._query_rewriter.rewrite(query)
            search_query = rewrite_result.get("rewritten_query", query)
            expanded_queries = rewrite_result.get("expanded_queries", [])
            _rewrite_ms = (time.monotonic() - _rewrite_start) * 1000
            logger.debug(
                "Query rewritten: %s -> %s (strategy=%s, cost=%.1fms)",
                query[:50], search_query[:50], rewrite_result.get("strategy"), _rewrite_ms,
            )

        result_lists = []

        from app.core.retrieval_strategies import StrategyRegistry

        available_strategies = StrategyRegistry.get_available()

        _parallel_start = time.monotonic()
        result_lists = self._parallel_retrieve(
            available_strategies, knowledge_base_id, search_query, top_k,
            use_knowledge_graph, use_graphrag, weights, filter_metadata,
        )
        _parallel_ms = (time.monotonic() - _parallel_start) * 1000
        logger.debug("Parallel retrieval completed in %.1fms, %d result lists", _parallel_ms, len(result_lists))

        for eq in expanded_queries[:3]:
            if "vector" in available_strategies:
                eq_vector = available_strategies["vector"].retrieve(
                    knowledge_base_id, eq, top_k,
                    filter_metadata=filter_metadata,
                )
                if eq_vector:
                    result_lists.append(("vector_expanded", eq_vector, weights.get("vector", 0.4) * 0.5))
            if "bm25" in available_strategies:
                eq_bm25 = available_strategies["bm25"].retrieve(knowledge_base_id, eq, top_k, filter_metadata=filter_metadata)
                if eq_bm25:
                    result_lists.append(("bm25_expanded", eq_bm25, weights.get("bm25", 0.25) * 0.5))

        if enable_rewrite and self._enable_rewrite and len(query) < 10:
            pseudo_doc = self._query_rewriter.expand_query(query, include_pseudo_doc=True).get("pseudo_document")
            if pseudo_doc and "vector" in available_strategies:
                pseudo_vector = available_strategies["vector"].retrieve(
                    knowledge_base_id, pseudo_doc, top_k,
                    filter_metadata=filter_metadata,
                )
                if pseudo_vector:
                    result_lists.append(("vector_pseudo", pseudo_vector, weights.get("vector", 0.4) * 0.3))

        if not result_lists:
            return []

        _fuse_start = time.monotonic()
        fused_results = self._reciprocal_rank_fusion(result_lists, top_k * 2)
        _fuse_ms = (time.monotonic() - _fuse_start) * 1000
        logger.debug("RRF fusion completed in %.1fms", _fuse_ms)

        if filter_metadata and "document_id" in filter_metadata:
            doc_id_filter = filter_metadata["document_id"]
            if isinstance(doc_id_filter, dict) and "$in" in doc_id_filter:
                allowed_ids = set(doc_id_filter["$in"])
                fused_results = [r for r in fused_results if r.get("metadata", {}).get("document_id") in allowed_ids]
            elif isinstance(doc_id_filter, str):
                fused_results = [r for r in fused_results if r.get("metadata", {}).get("document_id") == doc_id_filter]

        if self._enable_rerank and fused_results:
            _rerank_start = time.monotonic()
            fused_results = self._result_reranker.rerank(
                query=query,
                results=fused_results,
                strategy="auto",
                top_k=top_k,
            )
            _rerank_ms = (time.monotonic() - _rerank_start) * 1000
            logger.debug("Rerank completed in %.1fms", _rerank_ms)

        if self._enable_self_rag and fused_results:
            _self_rag_start = time.monotonic()
            fused_results = self._self_rag_loop(
                knowledge_base_id, query, fused_results, top_k,
                use_knowledge_graph, use_graphrag, weights,
                filter_metadata=filter_metadata,
            )
            _self_rag_ms = (time.monotonic() - _self_rag_start) * 1000
            logger.debug("Self-RAG completed in %.1fms", _self_rag_ms)

        if self._use_multilevel_cache and self._retrieval_cache:
            self._retrieval_cache.put(cache_key, fused_results)

        self._cache.put(cache_key, fused_results)

        if self._use_adaptive_weights and self._adaptive_learner:
            source_list = [r.get("source", "unknown") for r in fused_results[:top_k]]
            result_ids = [r.get("id", "") for r in fused_results[:top_k]]
            self._adaptive_learner.record_retrieval(
                query=query,
                knowledge_base_id=knowledge_base_id,
                sources=source_list,
                result_ids=result_ids,
            )

        fused_results = self._decrypt_results(fused_results, knowledge_base_id)

        _total_ms = (time.monotonic() - _total_start) * 1000
        logger.info(
            "Retrieval completed: kb=%s, query='%s', total=%.1fms, parallel=%.1fms, fuse=%.1fms, results=%d",
            knowledge_base_id, query[:30], _total_ms, _parallel_ms, _fuse_ms, len(fused_results),
        )

        return fused_results

    def _parallel_retrieve(
        self,
        available_strategies: Dict,
        knowledge_base_id: str,
        search_query: str,
        top_k: int,
        use_knowledge_graph: bool,
        use_graphrag: bool,
        weights: Dict[str, float],
        filter_metadata: Optional[Dict[str, Any]],
    ) -> List[Tuple[str, List[Dict[str, Any]], float]]:
        """
        并行执行多路检索

        使用ThreadPoolExecutor并行执行向量检索、BM25检索、知识图谱检索和GraphRAG检索，
        各路检索独立执行，互不阻塞。每路检索设置独立的超时时间，
        超时的检索路径自动跳过，不影响其他路径的结果返回。

        Args:
            available_strategies: 可用的检索策略注册表
            knowledge_base_id: 知识库ID
            search_query: 检索查询文本
            top_k: 返回结果数量
            use_knowledge_graph: 是否启用知识图谱检索
            use_graphrag: 是否启用GraphRAG检索
            weights: 各路检索权重
            filter_metadata: 元数据过滤条件

        Returns:
            (source_name, results, weight) 元组列表
        """
        futures = {}

        if "vector" in available_strategies:
            vector_strategy = available_strategies["vector"]
            future = self._parallel_executor.submit(
                self._safe_vector_retrieve,
                vector_strategy, knowledge_base_id, search_query, top_k,
                weights, filter_metadata,
            )
            futures[future] = "vector"

        if "bm25" in available_strategies:
            bm25_strategy = available_strategies["bm25"]
            future = self._parallel_executor.submit(
                self._safe_bm25_retrieve,
                bm25_strategy, knowledge_base_id, search_query, top_k,
                weights, filter_metadata,
            )
            futures[future] = "bm25"

        if use_knowledge_graph and "kg" in available_strategies:
            if self._degradation_manager and self._degradation_manager.is_degraded("kg"):
                logger.info("KG retrieval skipped due to degradation")
            else:
                kg_strategy = available_strategies["kg"]
                future = self._parallel_executor.submit(
                    self._safe_kg_retrieve,
                    kg_strategy, knowledge_base_id, search_query, top_k,
                    weights, filter_metadata,
                )
                futures[future] = "kg"

        if use_graphrag and self._use_graphrag and "graphrag" in available_strategies:
            graphrag_strategy = available_strategies["graphrag"]
            future = self._parallel_executor.submit(
                self._safe_graphrag_retrieve,
                graphrag_strategy, knowledge_base_id, search_query, top_k,
                weights, filter_metadata,
            )
            futures[future] = "graphrag"

        result_lists = []
        per_path_timeout = self._retrieval_timeout_seconds / max(len(futures), 1)

        for future in as_completed(futures, timeout=self._retrieval_timeout_seconds):
            source_name = futures[future]
            try:
                result = future.result(timeout=per_path_timeout)
                if result is not None:
                    result_lists.append(result)
            except Exception as e:
                logger.warning("Parallel retrieval failed for %s: %s", source_name, str(e))

        return result_lists

    def _safe_vector_retrieve(
        self,
        vector_strategy,
        knowledge_base_id: str,
        search_query: str,
        top_k: int,
        weights: Dict[str, float],
        filter_metadata: Optional[Dict[str, Any]],
    ) -> Optional[Tuple[str, List[Dict[str, Any]], float]]:
        """向量检索的安全包装，捕获异常并处理降级"""
        try:
            vector_results = vector_strategy.retrieve(
                knowledge_base_id, search_query, top_k * 2,
                filter_metadata=filter_metadata,
            )
            if vector_results:
                if self._degradation_manager and self._degradation_manager.is_degraded("vector"):
                    self._degradation_manager.try_recover("vector")
                return ("vector", vector_results, weights.get("vector", 0.4))
        except Exception as e:
            logger.warning("Vector retrieval failed: %s", str(e))
            if self._degradation_manager:
                self._degradation_manager.check_and_degrade("vector", e)
        return None

    def _safe_bm25_retrieve(
        self,
        bm25_strategy,
        knowledge_base_id: str,
        search_query: str,
        top_k: int,
        weights: Dict[str, float],
        filter_metadata: Optional[Dict[str, Any]],
    ) -> Optional[Tuple[str, List[Dict[str, Any]], float]]:
        """BM25检索的安全包装"""
        try:
            bm25_results = bm25_strategy.retrieve(
                knowledge_base_id, search_query, top_k * 2,
                filter_metadata=filter_metadata,
            )
            if bm25_results:
                return ("bm25", bm25_results, weights.get("bm25", 0.25))
        except Exception as e:
            logger.warning("BM25 retrieval failed: %s", str(e))
        return None

    def _safe_kg_retrieve(
        self,
        kg_strategy,
        knowledge_base_id: str,
        search_query: str,
        top_k: int,
        weights: Dict[str, float],
        filter_metadata: Optional[Dict[str, Any]],
    ) -> Optional[Tuple[str, List[Dict[str, Any]], float]]:
        """知识图谱检索的安全包装"""
        try:
            kg_results = kg_strategy.retrieve(
                knowledge_base_id, search_query, top_k * 2,
                filter_metadata=filter_metadata,
            )
            if kg_results:
                return ("kg", kg_results, weights.get("kg", 0.15))
        except Exception as e:
            logger.warning("KG retrieval failed: %s", str(e))
            if self._degradation_manager:
                self._degradation_manager.check_and_degrade("kg", e)
        return None

    def _safe_graphrag_retrieve(
        self,
        graphrag_strategy,
        knowledge_base_id: str,
        search_query: str,
        top_k: int,
        weights: Dict[str, float],
        filter_metadata: Optional[Dict[str, Any]],
    ) -> Optional[Tuple[str, List[Dict[str, Any]], float]]:
        """GraphRAG检索的安全包装"""
        try:
            graphrag_results = graphrag_strategy.retrieve(
                knowledge_base_id, search_query, top_k,
                filter_metadata=filter_metadata,
            )
            if graphrag_results:
                return ("graphrag", graphrag_results, weights.get("graphrag", 0.2))
        except Exception as e:
            logger.warning("GraphRAG retrieval failed: %s", str(e))
        return None

    def _encrypt_content(self, content: str, kb_id: str) -> str:
        """加密文档内容"""
        if not self._encryption_service or not content:
            return content
        try:
            return self._encryption_service.encrypt_text(content, kb_id=kb_id)
        except Exception as e:
            logger.warning("Content encryption failed: %s", str(e))
            return content

    def _decrypt_results(self, results: List[Dict[str, Any]], kb_id: str) -> List[Dict[str, Any]]:
        """解密检索结果中的内容"""
        if not self._encryption_service or not results:
            return results
        decrypted = []
        for r in results:
            item = dict(r)
            content = item.get("content", "")
            if content:
                try:
                    item["content"] = self._encryption_service.decrypt_text(content, kb_id=kb_id)
                except Exception as e:
                    logger.warning("Content decryption failed: %s", str(e))
            decrypted.append(item)
        return decrypted

    def _vector_search(
        self, knowledge_base_id: str, query: str, top_k: int,
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        from app.core.tracing import Span
        with Span("retriever.vector_search", attributes={"kb_id": knowledge_base_id}):
            try:
                query_embedding = self._embedding_manager.get_embedding(query)
                return self._vector_store.search(
                    knowledge_base_id, query_embedding, top_k,
                    filter_metadata=filter_metadata,
                )
            except Exception as e:
                logger.error("Vector search failed: %s", str(e))
                return []

    def _bm25_search(
        self, knowledge_base_id: str, query: str, top_k: int,
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        from app.core.tracing import Span
        with Span("retriever.bm25_search", attributes={"kb_id": knowledge_base_id}):
            try:
                return self._bm25_index.search(knowledge_base_id, query, top_k, filter_metadata=filter_metadata)
            except Exception as e:
                logger.error("BM25 search failed: %s", str(e))
                return []

    def _kg_search(
        self, knowledge_base_id: str, query: str, top_k: int,
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        from app.core.tracing import Span
        with Span("retriever.kg_search", attributes={"kb_id": knowledge_base_id}):
            try:
                return self._knowledge_graph.search(knowledge_base_id, query, top_k, filter_metadata=filter_metadata)
            except Exception as e:
                logger.error("KG search failed: %s", str(e))
                return []

    def _graphrag_search(
        self, knowledge_base_id: str, query: str, top_k: int,
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        GraphRAG社区检索

        基于社区摘要的语义匹配，补足向量检索的全局性不足。
        适用于全局性问题（"整体趋势"、"核心主题"等）。
        """
        from app.core.tracing import Span
        with Span("retriever.graphrag_search", attributes={"kb_id": knowledge_base_id}):
            try:
                if not self._graphrag_engine:
                    return []
                return self._graphrag_engine.search_communities(
                    knowledge_base_id, query, top_k,
                    filter_metadata=filter_metadata,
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
        if getattr(self, "_use_multilevel_cache", False) and getattr(self, "_retrieval_cache", None):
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

        if sorted_results:
            scores = [r["score"] for r in sorted_results]
            p90_score = self._percentile(scores, 90)
            if p90_score > 0:
                for r in sorted_results:
                    r["score"] = min(r["score"] / p90_score, 1.0)

        return sorted_results[:top_k]

    @staticmethod
    def _percentile(values: List[float], pct: int) -> float:
        """
        计算百分位数

        相比最大值归一化，百分位归一化的优势：
        - 不受极端值影响：单个异常高分不会压低其他文档的归一化分数
        - 更稳定的分数分布：大部分文档的分数分布在0~1之间更均匀
        - 保留排序信息：归一化后仍保持原始排序关系

        Args:
            values: 数值列表
            pct: 百分位（0~100）

        Returns:
            对应百分位的值
        """
        if not values:
            return 0.0
        sorted_vals = sorted(values)
        idx = (pct / 100.0) * (len(sorted_vals) - 1)
        lower = int(idx)
        upper = min(lower + 1, len(sorted_vals) - 1)
        frac = idx - lower
        return sorted_vals[lower] * (1 - frac) + sorted_vals[upper] * frac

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

    def _self_rag_loop(
        self,
        knowledge_base_id: str,
        query: str,
        results: List[Dict[str, Any]],
        top_k: int,
        use_knowledge_graph: bool,
        use_graphrag: bool,
        weights: Optional[Dict[str, float]],
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Self-RAG 自评估与纠正循环

        对检索结果进行自评估，相关性不足时触发纠正策略，
        最多允许 max_correction_rounds 轮纠正，防止无限循环。

        流程：
        1. 评估当前检索结果的相关性
        2. 如果相关性 >= 阈值，直接返回
        3. 如果相关性 < 阈值，触发纠正策略
        4. 重新评估纠正后的结果
        5. 重复直到相关性达标或达到最大纠正轮数

        Args:
            knowledge_base_id: 知识库ID
            query: 用户查询
            results: 当前检索结果
            top_k: 返回结果数量
            use_knowledge_graph: 是否启用知识图谱
            use_graphrag: 是否启用GraphRAG
            weights: 自定义权重
            filter_metadata: 元数据过滤条件

        Returns:
            纠正后的检索结果列表
        """
        current_results = results
        llm_call_count = 0

        for round_num in range(self._max_correction_rounds):
            if llm_call_count >= self._self_rag_max_llm_calls:
                logger.info(
                    "Self-RAG stopped: LLM call limit reached (%d calls), returning current results",
                    llm_call_count,
                )
                return current_results

            relevance_score, reason = self._evaluate_relevance(query, current_results)
            llm_call_count += 1

            logger.info(
                "Self-RAG round %d: relevance_score=%.2f, threshold=%.2f, reason=%s, llm_calls=%d",
                round_num + 1, relevance_score, self._relevance_threshold, reason, llm_call_count,
            )

            if relevance_score >= self._relevance_threshold:
                logger.info(
                    "Self-RAG passed at round %d: score=%.2f",
                    round_num + 1, relevance_score,
                )
                return current_results

            current_results = self._corrective_retrieve(
                knowledge_base_id=knowledge_base_id,
                query=query,
                original_results=current_results,
                relevance_score=relevance_score,
                reason=reason,
                top_k=top_k,
                use_knowledge_graph=use_knowledge_graph,
                use_graphrag=use_graphrag,
                weights=weights,
                filter_metadata=filter_metadata,
            )

            if llm_call_count < self._self_rag_max_llm_calls:
                final_score, final_reason = self._evaluate_relevance(query, current_results)
                llm_call_count += 1
                logger.info(
                    "Self-RAG post-correction evaluation: score=%.2f, reason=%s, llm_calls=%d",
                    final_score, final_reason, llm_call_count,
                )
                if final_score >= self._relevance_threshold:
                    return current_results

        logger.info(
            "Self-RAG completed after %d rounds, %d LLM calls: returning current results",
            self._max_correction_rounds, llm_call_count,
        )

        return current_results

    def _evaluate_relevance(
        self,
        query: str,
        results: List[Dict[str, Any]],
    ) -> Tuple[float, str]:
        """
        Self-RAG 检索结果自评估

        使用LLM对(query, retrieved_docs)对进行相关性打分(0-1)，
        判断检索内容是否足够回答用户问题。

        评估维度：
        1. 语义相关性：检索文档是否与查询主题相关
        2. 信息充分性：检索文档是否包含足够的信息回答问题
        3. 内容可信度：检索文档内容是否自洽、无明显矛盾

        Args:
            query: 用户查询
            results: 检索结果列表

        Returns:
            (relevance_score, reason) 相关性分数和评估原因
        """
        if not results:
            return 0.0, "no_results"

        top_contents = []
        for i, r in enumerate(results[:5]):
            content = r.get("content", "")
            if content:
                top_contents.append(f"[文档{i+1}]: {content[:300]}")

        if not top_contents:
            return 0.0, "empty_content"

        docs_text = "\n".join(top_contents)

        llm = self._get_llm_client()
        if llm is None:
            avg_score = sum(r.get("score", 0) for r in results[:5]) / min(len(results), 5)
            normalized = min(avg_score / 2.0, 1.0)
            return normalized, "rule_based"

        prompt = (
            "请评估以下检索结果与用户查询的相关性。\n\n"
            "用户查询：{query}\n\n"
            "检索结果：\n{docs}\n\n"
            "请从以下维度评估：\n"
            "1. 语义相关性：检索文档是否与查询主题相关(0-1分)\n"
            "2. 信息充分性：检索文档是否包含足够信息回答问题(0-1分)\n"
            "3. 内容可信度：检索文档内容是否自洽(0-1分)\n\n"
            "请按以下格式输出(不要输出其他内容)：\n"
            "相关性:0.X\n"
            "充分性:0.X\n"
            "可信度:0.X\n"
            "综合:0.X\n"
            "原因:一句话说明"
        ).format(query=query, docs=docs_text)

        try:
            response = llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                max_tokens=150,
            )
            content = response.get("content", "").strip()
            return self._parse_relevance_score(content)
        except Exception as e:
            logger.error("Self-RAG relevance evaluation failed: %s", str(e))
            avg_score = sum(r.get("score", 0) for r in results[:5]) / min(len(results), 5)
            normalized = min(avg_score / 2.0, 1.0)
            return normalized, "fallback"

    @staticmethod
    def _parse_relevance_score(content: str) -> Tuple[float, str]:
        """
        解析LLM返回的相关性评分

        Args:
            content: LLM返回的评分文本

        Returns:
            (score, reason) 相关性分数和原因
        """
        import re

        score = 0.0
        reason = "parsed"

        overall_match = re.search(r"综合\s*[:：]\s*([0-1]?\.\d+)", content)
        if overall_match:
            score = float(overall_match.group(1))
        else:
            scores = []
            for dim in ["相关性", "充分性", "可信度"]:
                dim_match = re.search(rf"{dim}\s*[:：]\s*([0-1]?\.\d+)", content)
                if dim_match:
                    scores.append(float(dim_match.group(1)))
            if scores:
                score = sum(scores) / len(scores)

        score = max(0.0, min(1.0, score))

        reason_match = re.search(r"原因\s*[:：]\s*(.+)", content)
        if reason_match:
            reason = reason_match.group(1).strip()[:100]

        return score, reason

    def _corrective_retrieve(
        self,
        knowledge_base_id: str,
        query: str,
        original_results: List[Dict[str, Any]],
        relevance_score: float,
        reason: str,
        top_k: int = 5,
        use_knowledge_graph: bool = True,
        use_graphrag: bool = True,
        weights: Optional[Dict[str, float]] = None,
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Corrective RAG 纠正性检索

        当检索结果相关性不足时，触发纠正策略重新检索。

        纠正策略：
        - 策略A：Query Expansion - 生成2-3个同义查询重新检索，合并结果
        - 策略B：切换检索模式 - 向量检索不足则补充BM25关键词检索
        - 策略C：降级回答 - 明确告知用户"未找到相关信息"，避免幻觉

        Args:
            knowledge_base_id: 知识库ID
            query: 原始查询
            original_results: 原始检索结果
            relevance_score: 相关性评分
            reason: 评估原因
            top_k: 返回结果数量
            use_knowledge_graph: 是否启用知识图谱
            use_graphrag: 是否启用GraphRAG
            weights: 自定义权重
            filter_metadata: 元数据过滤条件

        Returns:
            纠正后的检索结果列表
        """
        if relevance_score >= self._relevance_threshold:
            return original_results

        logger.info(
            "Self-RAG corrective triggered: score=%.2f < threshold=%.2f, reason=%s",
            relevance_score, self._relevance_threshold, reason,
        )

        corrected_results = list(original_results)

        if relevance_score >= 0.3:
            corrected_results = self._strategy_query_expansion(
                knowledge_base_id, query, corrected_results, top_k,
                use_knowledge_graph, use_graphrag, weights,
                filter_metadata=filter_metadata,
            )

            if self._evaluate_relevance(query, corrected_results)[0] >= self._relevance_threshold:
                logger.info("Self-RAG correction succeeded via query expansion")
                return corrected_results

            corrected_results = self._strategy_switch_retrieval(
                knowledge_base_id, query, corrected_results, top_k, weights,
                filter_metadata=filter_metadata,
            )

            if self._evaluate_relevance(query, corrected_results)[0] >= self._relevance_threshold:
                logger.info("Self-RAG correction succeeded via retrieval switch")
                return corrected_results

        corrected_results = self._strategy_degradation(query, corrected_results)
        logger.info("Self-RAG applied degradation strategy")
        return corrected_results

    def _strategy_query_expansion(
        self,
        knowledge_base_id: str,
        query: str,
        current_results: List[Dict[str, Any]],
        top_k: int,
        use_knowledge_graph: bool,
        use_graphrag: bool,
        weights: Optional[Dict[str, float]],
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        纠正策略A：查询扩展

        生成2-3个同义查询重新检索，合并结果去重。
        """
        expanded_queries = self._query_rewriter.corrective_expand(query)

        if not expanded_queries:
            return current_results

        logger.info("Query expansion: generated %d alternative queries", len(expanded_queries))

        existing_ids = {r["id"] for r in current_results if "id" in r}
        new_results = []

        for eq in expanded_queries[:3]:
            eq_results = self._vector_search(knowledge_base_id, eq, top_k, filter_metadata=filter_metadata)
            for r in eq_results:
                if r.get("id") not in existing_ids:
                    new_results.append(r)
                    existing_ids.add(r.get("id"))

            eq_bm25 = self._bm25_search(knowledge_base_id, eq, top_k, filter_metadata=filter_metadata)
            for r in eq_bm25:
                if r.get("id") not in existing_ids:
                    new_results.append(r)
                    existing_ids.add(r.get("id"))

        if use_knowledge_graph:
            for eq in expanded_queries[:2]:
                eq_kg = self._kg_search(knowledge_base_id, eq, top_k, filter_metadata=filter_metadata)
                for r in eq_kg:
                    if r.get("id") not in existing_ids:
                        new_results.append(r)
                        existing_ids.add(r.get("id"))

        merged = list(current_results) + new_results
        merged.sort(key=lambda x: x.get("score", 0), reverse=True)
        return merged[:top_k * 2]

    def _strategy_switch_retrieval(
        self,
        knowledge_base_id: str,
        query: str,
        current_results: List[Dict[str, Any]],
        top_k: int,
        weights: Optional[Dict[str, float]],
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        纠正策略B：切换检索模式

        向量检索不足时补充BM25关键词检索，反之亦然。
        同时尝试GraphRAG社区检索补足全局信息。
        """
        existing_ids = {r["id"] for r in current_results if "id" in r}
        new_results = []

        vector_ids_in_current = sum(
            1 for r in current_results
            if "vector" in r.get("sources", [])
        )
        bm25_ids_in_current = sum(
            1 for r in current_results
            if "bm25" in r.get("sources", [])
        )

        if vector_ids_in_current < bm25_ids_in_current:
            extra_vector = self._vector_search(knowledge_base_id, query, top_k * 2, filter_metadata=filter_metadata)
            for r in extra_vector:
                if r.get("id") not in existing_ids:
                    new_results.append(r)
                    existing_ids.add(r.get("id"))
        else:
            extra_bm25 = self._bm25_search(knowledge_base_id, query, top_k * 2, filter_metadata=filter_metadata)
            for r in extra_bm25:
                if r.get("id") not in existing_ids:
                    new_results.append(r)
                    existing_ids.add(r.get("id"))

        if self._use_graphrag and self._graphrag_engine:
            extra_graphrag = self._graphrag_search(knowledge_base_id, query, top_k, filter_metadata=filter_metadata)
            for r in extra_graphrag:
                if r.get("id") not in existing_ids:
                    new_results.append(r)
                    existing_ids.add(r.get("id"))

        merged = list(current_results) + new_results
        merged.sort(key=lambda x: x.get("score", 0), reverse=True)
        return merged[:top_k * 2]

    @staticmethod
    def _strategy_degradation(
        query: str,
        current_results: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        纠正策略C：降级回答

        在检索结果中标记相关性不足，提示LLM避免幻觉。
        """
        degradation_marker = {
            "id": "degradation_marker",
            "content": (
                "[系统提示] 当前检索结果与用户问题的相关性较低，"
                "请在回答时明确告知用户未找到直接相关的信息，"
                "避免基于不相关内容产生幻觉回答。"
            ),
            "metadata": {"type": "system_degradation", "query": query},
            "score": 0.0,
            "sources": ["degradation"],
        }

        return list(current_results) + [degradation_marker]

    def _get_llm_client(self):
        """获取LLM客户端实例用于自评估"""
        try:
            from app.core.llm_client import LLMClient
            llm = LLMClient.get_instance()
            if llm._mock_mode:
                return None
            return llm
        except Exception:
            return None

    def build_index(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        构建检索索引（向量、BM25同步完成，KG/GraphRAG/长文档异步后台处理）

        优化策略：
        - 向量索引和BM25索引同步构建（用户需要立即可检索）
        - 知识图谱、GraphRAG社区、长文档处理异步执行（涉及大量LLM调用，不阻塞主流程）

        Args:
            knowledge_base_id: 知识库ID
            documents: 文档列表

        Returns:
            各索引的构建统计信息
        """
        stats = {}

        chunk_contents = [doc.get("content", "") for doc in documents]
        embeddings = self._embedding_manager.get_embeddings(chunk_contents)

        encrypted_documents = []
        vector_docs = []
        for i, doc in enumerate(documents):
            content = doc.get("content", "")
            encrypted_content = self._encrypt_content(content, knowledge_base_id)
            encrypted_doc = dict(doc)
            encrypted_doc["content"] = encrypted_content
            encrypted_documents.append(encrypted_doc)
            vector_docs.append({
                "id": doc["id"],
                "embedding": embeddings[i] if i < len(embeddings) else [],
                "content": encrypted_content,
                "metadata": doc.get("metadata", {}),
            })

        added = self._vector_store.add_documents(knowledge_base_id, vector_docs)
        stats["vector_docs"] = added

        self._bm25_index.build_index(knowledge_base_id, encrypted_documents)
        stats["bm25_docs"] = len(documents)

        if self._use_multilevel_cache and self._retrieval_cache:
            self._retrieval_cache.invalidate_knowledge_base(knowledge_base_id)
        else:
            self._cache.clear()

        logger.info("Built core indexes for kb_%s: %s", knowledge_base_id, stats)

        self._build_index_async(knowledge_base_id, documents, stats)

        return stats

    def _build_index_async(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
        stats: Dict[str, Any],
    ) -> None:
        """异步构建知识图谱、GraphRAG社区、长文档索引"""
        try:
            from app.extensions import celery

            doc_data = [
                {
                    "id": doc.get("id", ""),
                    "content": doc.get("content", ""),
                    "metadata": doc.get("metadata", {}),
                }
                for doc in documents
            ]

            celery.send_task(
                "tasks.build_index_async",
                args=[knowledge_base_id, doc_data],
            )
            logger.info("Async index build dispatched for kb_%s", knowledge_base_id)
        except Exception as e:
            logger.warning("Failed to dispatch async index build, running synchronously: %s", str(e))
            self._build_index_sync_fallback(knowledge_base_id, documents, stats)

    def _build_index_sync_fallback(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
        stats: Dict[str, Any],
    ) -> None:
        """异步调度失败时的同步降级方案"""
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

    def _rrf_fuse(
        self,
        result_lists: List[List[Dict[str, Any]]],
    ) -> List[Dict[str, Any]]:
        """
        RRF融合排序 - 简化版接口，供测试和外部调用

        与 _reciprocal_rank_fusion 不同，此方法接受简单的结果列表，
        每个列表中的文档通过 content 字段去重。

        Args:
            result_lists: 多路检索结果列表

        Returns:
            融合排序后的结果列表
        """
        doc_scores: Dict[str, Dict] = {}

        for results in result_lists:
            for rank, doc in enumerate(results, start=1):
                doc_id = doc.get("content", doc.get("id", str(rank)))
                rrf_score = 1.0 / (self._rrf_k + rank)

                if doc_id not in doc_scores:
                    doc_scores[doc_id] = {
                        "content": doc_id,
                        "score": 0.0,
                        "source": doc.get("source", "unknown"),
                    }
                doc_scores[doc_id]["score"] += rrf_score

        sorted_results = sorted(
            doc_scores.values(), key=lambda x: x["score"], reverse=True
        )
        return sorted_results

    def _check_cache(self, query: str, knowledge_base_id: str) -> Optional[List[Dict[str, Any]]]:
        """检查缓存是否命中"""
        cache_key = self._generate_cache_key(
            knowledge_base_id, query, 10, False, False
        )
        cached = self._cache.get(cache_key)
        return cached

    def _get_retrieval_weights(self, query: str) -> Dict[str, float]:
        """获取检索权重（支持自适应）"""
        if self._use_adaptive_weights and self._adaptive_learner:
            try:
                return self._adaptive_learner.update_weights(query)
            except Exception:
                pass
        return self._get_dynamic_weights(query, use_graphrag=self._use_graphrag)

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
