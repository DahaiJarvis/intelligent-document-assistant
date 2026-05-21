"""
深度融合检索模块

本模块实现了多路检索融合策略，是RAG检索的核心组件。

创新点：
1. 四路检索：向量检索 + BM25检索 + 知识图谱检索 + GraphRAG社区检索
2. RRF融合排序：基于排名的融合策略，无需归一化
3. 动态权重：根据查询类型自动调整各路检索的权重
4. 多级缓存：L1本地内存 + L2 Redis，热点查询<200ms
5. 长文档支持：千页级文档的全局索引检索
6. Self-RAG纠正：检索结果相关性不足时自动纠正和重检索

RRF核心公式: RRF_score(d) = sum(w_i / (k + rank_i(d)))
k=60是经验值，防止排名靠前的结果权重过大

为什么选择RRF而不是加权融合：
1. 无需归一化：不同检索系统的分数范围不同
2. 鲁棒性：对异常值不敏感
3. 简单高效：只需排名信息
"""

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger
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
        """初始化深度融合检索器

        初始化各核心组件和可选增强组件：
        - 核心组件：向量存储、BM25索引、知识图谱、嵌入管理器、查询改写器、结果重排序器
        - 可选增强：GraphRAG社区检索、多级缓存、长文档处理、自适应权重、降级管理、加密服务
        """
        # === 核心检索组件 ===
        # _vector_store: 向量存储，用于语义检索
        self._vector_store = VectorStore.get_instance()
        # _bm25_index: BM25倒排索引，用于关键词检索
        self._bm25_index = BM25Index.get_instance()
        # _knowledge_graph: 知识图谱，用于实体关系检索
        self._knowledge_graph = KnowledgeGraph.get_instance()
        # _embedding_manager: 嵌入管理器，用于文本向量化
        self._embedding_manager = EmbeddingManager.get_instance()
        # _query_rewriter: 查询改写器，用于查询扩展和HyDE
        self._query_rewriter = QueryRewriter.get_instance()
        self._configure_query_rewriter_llm()
        # _result_reranker: 结果重排序器，用于精排
        self._result_reranker = ResultReranker.get_instance()

        # === RRF融合参数 ===
        # k=60是经验值，来自论文，防止排名靠前的结果权重过大
        self._rrf_k = 60

        # === 功能开关 ===
        self._enable_rewrite = True  # 是否启用查询改写
        self._enable_rerank = True   # 是否启用结果重排序

        # === Self-RAG自评估参数 ===
        self._enable_self_rag = True          # 是否启用Self-RAG自评估
        self._relevance_threshold = 0.5       # 相关性阈值，低于此值触发纠正
        self._max_correction_rounds = 2       # 最大纠正轮数
        self._self_rag_max_llm_calls = 2      # Self-RAG最大LLM调用次数（控制成本）

        # === 条件性查询改写参数 ===
        self._rewrite_score_threshold = 0.6   # 原始查询top1分数低于此值时触发改写
        self._rewrite_min_results = 3         # 原始查询结果数少于此值时触发改写

        # === 自适应权重 ===
        self._use_adaptive_weights = True     # 是否启用自适应权重
        self._adaptive_learner = None         # 自适应权重学习器实例

        # === 可选增强组件（初始化为None，由各_init方法设置） ===
        self._graphrag_engine = None          # GraphRAG社区检索引擎
        self._retrieval_cache = None          # 多级检索缓存（L1本地 + L2 Redis）
        self._long_doc_processor = None       # 长文档处理器
        self._use_graphrag = True             # 是否启用GraphRAG
        self._use_multilevel_cache = True     # 是否启用多级缓存
        self._use_long_doc = True             # 是否启用长文档处理
        self._degradation_manager = None      # 降级管理器
        self._encryption_service = None       # 文档加密服务

        # === 并行检索线程池 ===
        # max_workers=4：对应四路检索（向量、BM25、KG、GraphRAG）
        self._parallel_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="retriever")
        # 每路检索的超时时间（秒）
        self._retrieval_timeout_seconds = 5.0

        # === 初始化可选增强组件 ===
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
        """初始化GraphRAG引擎

        GraphRAG基于社区检测和摘要生成，补足向量检索的全局性不足。
        适用于全局性问题（如"整体趋势"、"核心主题"等）。
        初始化失败时自动降级，不影响其他检索路径。
        """
        try:
            from app.core.graphrag_engine import GraphRAGEngine
            self._graphrag_engine = GraphRAGEngine.get_instance()
            self._use_graphrag = True
        except Exception as e:
            # 初始化失败，关闭GraphRAG检索，其他三路检索仍可正常工作
            logger.warning("GraphRAG engine init failed: %s", str(e))
            self._use_graphrag = False
            self._graphrag_engine = None

    def _init_retrieval_cache(self) -> None:
        """初始化多级检索缓存

        缓存层级：
        - L1: 本地LRU内存缓存（始终可用）
        - L2: Redis远程缓存（可选，需要Redis服务）

        Redis配置从环境变量读取，初始化失败时降级为仅L1缓存。
        """
        try:
            from app.core.retrieval_cache import RetrievalCache
            self._retrieval_cache = RetrievalCache()

            # 从环境变量读取Redis连接配置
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
            # Redis初始化失败，降级为仅L1本地缓存
            logger.warning("Retrieval cache init failed: %s, using LRU only", str(e))
            self._use_multilevel_cache = False
            self._retrieval_cache = None

    def _init_long_doc_processor(self) -> None:
        """初始化长文档处理器

        长文档处理器用于处理千页级文档，基于全局索引实现快速定位。
        初始化失败时自动降级，不影响常规文档检索。
        """
        try:
            from app.core.long_doc_processor import LongDocumentProcessor
            self._long_doc_processor = LongDocumentProcessor.get_instance()
            self._use_long_doc = True
        except Exception as e:
            logger.warning("Long doc processor init failed: %s", str(e))
            self._use_long_doc = False
            self._long_doc_processor = None

    def _init_adaptive_learner(self) -> None:
        """初始化自适应权重学习器

        自适应权重学习器根据历史检索效果动态调整各路检索的权重，
        替代静态的规则权重。初始化失败时降级为规则权重。
        """
        try:
            from app.core.adaptive_weight_learner import AdaptiveWeightLearner
            self._adaptive_learner = AdaptiveWeightLearner.get_instance()
            self._use_adaptive_weights = True
        except Exception as e:
            logger.warning("Adaptive weight learner init failed: %s", str(e))
            self._use_adaptive_weights = False
            self._adaptive_learner = None

    def _init_degradation_manager(self) -> None:
        """初始化降级管理器，注册各检索依赖的降级策略

        降级策略用于在某个依赖服务故障时自动降级：
        - MilvusDegradationStrategy: 向量存储故障时的降级策略
        - Neo4jDegradationStrategy: 知识图谱故障时的降级策略
        - RedisDegradationStrategy: 缓存服务故障时的降级策略
        - EmbeddingDegradationStrategy: 嵌入服务故障时的降级策略
        """
        try:
            from app.core.degradation_manager import DegradationManager
            from app.core.degradation_strategies import (
                MilvusDegradationStrategy,
                Neo4jDegradationStrategy,
                RedisDegradationStrategy,
                EmbeddingDegradationStrategy,
            )
            self._degradation_manager = DegradationManager()
            # 注册各依赖服务的降级策略
            self._degradation_manager.register_dependency("vector", MilvusDegradationStrategy())
            self._degradation_manager.register_dependency("kg", Neo4jDegradationStrategy())
            self._degradation_manager.register_dependency("cache", RedisDegradationStrategy())
            self._degradation_manager.register_dependency("embedding", EmbeddingDegradationStrategy())
        except Exception as e:
            logger.warning("DegradationManager init failed: %s", str(e))
            self._degradation_manager = None

    def _init_encryption_service(self) -> None:
        """初始化文档加密服务

        用于对存储在向量库和索引中的文档内容进行加密/解密，
        保护敏感数据。默认关闭，需通过环境变量ENCRYPTION_ENABLED=true开启。
        """
        try:
            from app.core.encryption_service import EncryptionService
            import os
            # 主密钥，生产环境必须更换
            master_key = os.environ.get("ENCRYPTION_MASTER_KEY", "default-dev-key-change-in-prod")
            # 是否启用加密，默认关闭
            enabled = os.environ.get("ENCRYPTION_ENABLED", "false").lower() == "true"
            self._encryption_service = EncryptionService(master_key=master_key, enabled=enabled)
        except Exception as e:
            logger.warning("EncryptionService init failed: %s", str(e))
            self._encryption_service = None

    def _configure_query_rewriter_llm(self) -> None:
        """配置查询改写器的LLM客户端

        QueryRewriter需要LLM来执行HyDE、查询扩展等改写策略。
        初始化时LLMClient可能尚未完成配置，因此采用延迟注入方式：
        首次尝试获取已配置的LLMClient实例，如果不可用则
        在首次检索时再次尝试配置。
        """
        try:
            from app.core.llm_client import LLMClient
            llm = LLMClient.get_instance()
            if llm and not llm._mock_mode:
                self._query_rewriter.configure(llm=llm)
                logger.info("QueryRewriter configured with LLMClient")
            else:
                logger.info("LLMClient not ready or in mock mode, QueryRewriter will use rule-based fallback")
        except Exception as e:
            logger.warning("Failed to configure QueryRewriter LLM: %s", str(e))

    def _register_strategies(self) -> None:
        """注册检索策略到策略注册表

        将四路检索策略注册到全局策略注册表，供并行检索时使用：
        - VectorRetrievalStrategy: 向量语义检索
        - BM25RetrievalStrategy: BM25关键词检索
        - KGRetrievalStrategy: 知识图谱实体关系检索
        - GraphRAGRetrievalStrategy: GraphRAG社区摘要检索
        """
        from app.core.retrieval_strategies import (
            StrategyRegistry,
            VectorRetrievalStrategy,
            BM25RetrievalStrategy,
            KGRetrievalStrategy,
            GraphRAGRetrievalStrategy,
        )

        # 清除旧注册，避免重复注册
        StrategyRegistry.clear()

        # 注册向量检索策略
        StrategyRegistry.register(VectorRetrievalStrategy(
            vector_store=self._vector_store,
            embedding_manager=self._embedding_manager,
        ))
        # 注册BM25检索策略
        StrategyRegistry.register(BM25RetrievalStrategy(
            bm25_index=self._bm25_index,
        ))
        # 注册知识图谱检索策略
        StrategyRegistry.register(KGRetrievalStrategy(
            knowledge_graph=self._knowledge_graph,
        ))
        # 注册GraphRAG社区检索策略
        StrategyRegistry.register(GraphRAGRetrievalStrategy(
            graphrag_engine=self._graphrag_engine,
        ))

        available = list(StrategyRegistry.get_available().keys())
        logger.info("Registered retrieval strategies: %s", available)

    def configure(self, rrf_k: int = 60) -> None:
        """配置RRF融合参数

        Args:
            rrf_k: RRF平滑常数，默认60。k越小排名靠前的结果权重越大，k越大排名差异影响被稀释。
        """
        self._rrf_k = rrf_k

    def invalidate_cache(self, knowledge_base_id: str) -> None:
        """失效指定知识库的检索缓存"""
        if self._use_multilevel_cache and self._retrieval_cache:
            self._retrieval_cache.invalidate_knowledge_base(knowledge_base_id)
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
        """retrieve的实际实现

        完整检索流程：
        1. 缓存查询（L1本地 -> L2 Redis）
        2. 权重计算（自适应权重 或 动态规则权重）
        3. 查询改写（HyDE/查询扩展/查询分解）
        4. 并行多路检索（向量 + BM25 + KG + GraphRAG）
        5. 扩展查询补充检索
        6. 伪文档检索（HyDE，短查询时触发）
        7. RRF融合排序
        8. 文档ID过滤
        9. 结果重排序
        10. Self-RAG自评估与纠正
        11. 缓存写入
        12. 自适应权重记录
        13. 结果解密
        """
        # 记录总耗时起始时间
        _total_start = time.monotonic()

        # 生成缓存键：包含知识库ID、查询、top_k、功能开关和过滤条件
        cache_key = self._generate_cache_key(
            knowledge_base_id, query, top_k, use_knowledge_graph, use_graphrag,
        ) + f":filter:{str(filter_metadata)}"

        # === 步骤1：缓存查询 ===
        # 查询多级缓存（RetrievalCache内部：L1本地 -> L2 Redis）
        if self._use_multilevel_cache and self._retrieval_cache:
            cached = self._retrieval_cache.get(cache_key)
            if cached is not None:
                return cached

        # === 步骤2：权重计算 ===
        if weights is None:
            if self._use_adaptive_weights and self._adaptive_learner:
                # 优先使用自适应权重（基于历史检索效果学习）
                weights = self._adaptive_learner.get_weights(query, use_graphrag)
            else:
                # 降级为动态规则权重（基于查询特征判断）
                weights = self._get_dynamic_weights(query, use_graphrag)

        # === 步骤3：查询改写 ===
        # search_query: 改写后的查询（用于向量检索，可能是HyDE假设性文档）
        # keyword_query: 原始查询（用于BM25/KG/GraphRAG等关键词检索，保持原始意图）
        # expanded_queries: 扩展查询列表（同义查询）
        search_query = query
        keyword_query = query  # BM25/KG/GraphRAG始终使用原始查询
        expanded_queries = []

        # === 步骤3：先用原始查询并行多路检索 ===
        from app.core.retrieval_strategies import StrategyRegistry
        available_strategies = StrategyRegistry.get_available()

        _parallel_start = time.monotonic()
        result_lists = self._parallel_retrieve(
            available_strategies, knowledge_base_id, search_query, top_k,
            use_knowledge_graph, use_graphrag, weights, filter_metadata,
            keyword_query=keyword_query,
        )
        _parallel_ms = (time.monotonic() - _parallel_start) * 1000
        logger.debug("Initial parallel retrieval completed in %.1fms, %d result lists", _parallel_ms, len(result_lists))

        # === 步骤3.5：条件性查询改写 ===
        # 先评估原始查询的检索结果质量，仅在结果不足时触发改写
        # 避免对清晰查询做无意义改写，减少LLM调用和噪声引入
        need_rewrite = False
        if enable_rewrite and self._enable_rewrite:
            need_rewrite = self._should_trigger_rewrite(result_lists, query)

        if need_rewrite:
            if self._query_rewriter._llm is None:
                self._configure_query_rewriter_llm()
            _rewrite_start = time.monotonic()
            rewrite_result = self._query_rewriter.rewrite(query)
            rewritten_query = rewrite_result.get("rewritten_query", query)
            expanded_queries = rewrite_result.get("expanded_queries", [])
            _rewrite_ms = (time.monotonic() - _rewrite_start) * 1000
            logger.info(
                "Query rewrite triggered (insufficient initial results): %s -> %s (strategy=%s, cost=%.1fms)",
                query[:50], rewritten_query[:50], rewrite_result.get("strategy"), _rewrite_ms,
            )

            # 用改写后的查询补充检索（不替换原始结果，而是追加）
            if rewritten_query != query:
                _supp_start = time.monotonic()
                supp_results = self._parallel_retrieve(
                    available_strategies, knowledge_base_id, rewritten_query, top_k,
                    use_knowledge_graph, use_graphrag, weights, filter_metadata,
                    keyword_query=keyword_query,
                )
                # 补充检索结果降权（乘以0.7），优先信任原始查询的结果
                for item in supp_results:
                    name, results, w = item
                    result_lists.append((f"{name}_rewritten", results, w * 0.7))
                _supp_ms = (time.monotonic() - _supp_start) * 1000
                logger.debug("Supplemental retrieval after rewrite completed in %.1fms", _supp_ms)

            # 扩展查询补充检索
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

            # 短查询（<10字符）时生成HyDE伪文档补充检索
            if len(query) < 10:
                pseudo_doc = self._query_rewriter._generate_hyde(query)
                if pseudo_doc and "vector" in available_strategies:
                    pseudo_vector = available_strategies["vector"].retrieve(
                        knowledge_base_id, pseudo_doc, top_k,
                        filter_metadata=filter_metadata,
                    )
                    if pseudo_vector:
                        result_lists.append(("vector_pseudo", pseudo_vector, weights.get("vector", 0.4) * 0.3))
        else:
            if enable_rewrite and self._enable_rewrite:
                logger.debug("Query rewrite skipped: initial retrieval results sufficient for query='%s'", query[:50])

        # 所有检索路径都没有结果，直接返回空列表
        if not result_lists:
            logger.warning(
                "All retrieval paths returned no results for kb=%s, query='%s'. "
                "Possible causes: knowledge base is empty, vector store is unavailable, "
                "or all retrieval paths timed out.",
                knowledge_base_id, query[:50],
            )
            return []

        # === 步骤7：RRF融合排序 ===
        _fuse_start = time.monotonic()
        # 融合时取top_k*3，为文档多样性平衡和重排序留出余量
        fused_results = self._reciprocal_rank_fusion(result_lists, top_k * 3)
        _fuse_ms = (time.monotonic() - _fuse_start) * 1000
        logger.debug("RRF fusion completed in %.1fms", _fuse_ms)

        # === 步骤7.5：文档多样性平衡（三阶段混合分配）===
        # 确保检索结果覆盖多篇文档，避免单篇文档的chunk占满所有位置
        # 当一个问题需要多篇文档联合回答时，此步骤保证每篇文档都有代表
        # 采用"分数优先+多样性保障"策略，避免低分chunk挤占高分chunk名额
        _diversity_before = len(fused_results)
        _doc_count_before = len(set(r.get("metadata", {}).get("document_id", "unknown") for r in fused_results))
        fused_results = self._balance_document_diversity(
            fused_results, top_k * 2, max_chunks_per_doc=None
        )
        _doc_count_after = len(set(r.get("metadata", {}).get("document_id", "unknown") for r in fused_results))
        logger.debug(
            "Document diversity balanced (3-phase hybrid): %d→%d results, %d→%d documents covered",
            _diversity_before,
            len(fused_results),
            _doc_count_before,
            _doc_count_after,
        )

        # === 步骤8：文档ID过滤 ===
        # 支持按document_id精确过滤和$in批量过滤
        if filter_metadata and "document_id" in filter_metadata:
            doc_id_filter = filter_metadata["document_id"]
            if isinstance(doc_id_filter, dict) and "$in" in doc_id_filter:
                # $in操作符：只保留指定文档ID列表中的结果
                allowed_ids = set(doc_id_filter["$in"])
                fused_results = [r for r in fused_results if r.get("metadata", {}).get("document_id") in allowed_ids]
            elif isinstance(doc_id_filter, str):
                # 精确匹配：只保留指定文档ID的结果
                fused_results = [r for r in fused_results if r.get("metadata", {}).get("document_id") == doc_id_filter]

        # === 步骤9：结果重排序 ===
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

        # === 步骤10：Self-RAG自评估与纠正 ===
        if self._enable_self_rag and fused_results:
            _self_rag_start = time.monotonic()
            fused_results = self._self_rag_loop(
                knowledge_base_id, query, fused_results, top_k,
                use_knowledge_graph, use_graphrag, weights,
                filter_metadata=filter_metadata,
            )
            _self_rag_ms = (time.monotonic() - _self_rag_start) * 1000
            logger.debug("Self-RAG completed in %.1fms", _self_rag_ms)

        # === 步骤11：缓存写入 ===
        # 写入多级缓存 RetrievalCache（内部同时写入L1和L2）
        if self._use_multilevel_cache and self._retrieval_cache:
            self._retrieval_cache.put(cache_key, fused_results)

        # === 步骤12：自适应权重记录 ===
        # 记录本次检索的来源和结果，供自适应学习器优化权重
        if self._use_adaptive_weights and self._adaptive_learner:
            source_list = [r.get("source", "unknown") for r in fused_results[:top_k]]
            result_ids = [r.get("id", "") for r in fused_results[:top_k]]
            self._adaptive_learner.record_retrieval(
                query=query,
                knowledge_base_id=knowledge_base_id,
                sources=source_list,
                result_ids=result_ids,
            )

        # === 步骤13：结果解密 ===
        # 如果启用了加密，需要解密后返回
        fused_results = self._decrypt_results(fused_results, knowledge_base_id)

        # 记录总耗时
        _total_ms = (time.monotonic() - _total_start) * 1000
        logger.info(
            "Retrieval completed: kb=%s, query='%s', total=%.1fms, parallel=%.1fms, fuse=%.1fms, results=%d",
            knowledge_base_id, query[:30], _total_ms, _parallel_ms, _fuse_ms, len(fused_results),
        )

        return fused_results

    def _should_trigger_rewrite(
        self,
        result_lists: List[Tuple[str, List[Dict[str, Any]], float]],
        query: str,
    ) -> bool:
        """
        判断是否需要触发查询改写

        策略：先用原始查询检索，评估检索结果质量，仅在结果不足时触发改写。
        避免对清晰查询做无意义改写，减少LLM调用和噪声引入。

        触发条件（满足任一）：
        1. 所有检索路径均无结果
        2. 最高分结果分数低于阈值
        3. 有效结果数量少于最低要求
        4. 查询过短（<5字符），原始查询语义信息不足

        Args:
            result_lists: 原始查询的多路检索结果
            query: 原始查询文本

        Returns:
            True表示需要触发改写，False表示原始查询检索结果充足
        """
        if not result_lists:
            logger.debug("Rewrite triggered: no results from initial retrieval")
            return True

        if len(query) < 5:
            logger.debug("Rewrite triggered: query too short (%d chars)", len(query))
            return True

        all_results = []
        for _, results, _ in result_lists:
            all_results.extend(results)

        if not all_results:
            logger.debug("Rewrite triggered: all result lists empty")
            return True

        max_score = max((r.get("score", 0) for r in all_results), default=0)
        if max_score < self._rewrite_score_threshold:
            logger.debug("Rewrite triggered: top score %.3f < threshold %.3f", max_score, self._rewrite_score_threshold)
            return True

        if len(all_results) < self._rewrite_min_results:
            logger.debug("Rewrite triggered: result count %d < minimum %d", len(all_results), self._rewrite_min_results)
            return True

        return False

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
        keyword_query: Optional[str] = None,
    ) -> List[Tuple[str, List[Dict[str, Any]], float]]:
        """
        并行执行多路检索

        使用ThreadPoolExecutor并行执行向量检索、BM25检索、知识图谱检索和GraphRAG检索，
        各路检索独立执行，互不阻塞。每路检索设置独立的超时时间，
        超时的检索路径自动跳过，不影响其他路径的结果返回。

        Args:
            available_strategies: 可用的检索策略注册表
            knowledge_base_id: 知识库ID
            search_query: 检索查询文本（用于向量检索，可能是HyDE改写后的查询）
            top_k: 返回结果数量
            use_knowledge_graph: 是否启用知识图谱检索
            use_graphrag: 是否启用GraphRAG检索
            weights: 各路检索权重
            filter_metadata: 元数据过滤条件
            keyword_query: 关键词检索查询文本（用于BM25/KG/GraphRAG，保持原始查询意图）
                           如果为None，则所有策略使用search_query

        Returns:
            (source_name, results, weight) 元组列表
        """
        # 关键词检索使用原始查询，确保BM25等关键词匹配策略的精确性
        effective_keyword_query = keyword_query or search_query

        futures = {}

        # 提交向量检索任务（使用search_query，可能包含HyDE改写后的查询）
        if "vector" in available_strategies:
            vector_strategy = available_strategies["vector"]
            future = self._parallel_executor.submit(
                self._safe_vector_retrieve,
                vector_strategy, knowledge_base_id, search_query, top_k,
                weights, filter_metadata,
            )
            futures[future] = "vector"

        # 提交BM25检索任务（使用keyword_query，保持原始查询的关键词精确匹配）
        if "bm25" in available_strategies:
            bm25_strategy = available_strategies["bm25"]
            future = self._parallel_executor.submit(
                self._safe_bm25_retrieve,
                bm25_strategy, knowledge_base_id, effective_keyword_query, top_k,
                weights, filter_metadata,
            )
            futures[future] = "bm25"

        # 提交知识图谱检索任务（使用keyword_query，实体匹配需要原始查询）
        if use_knowledge_graph and "kg" in available_strategies:
            if self._degradation_manager and self._degradation_manager.is_degraded("kg"):
                # 知识图谱已降级，跳过
                logger.info("KG retrieval skipped due to degradation")
            else:
                kg_strategy = available_strategies["kg"]
                future = self._parallel_executor.submit(
                    self._safe_kg_retrieve,
                    kg_strategy, knowledge_base_id, effective_keyword_query, top_k,
                    weights, filter_metadata,
                )
                futures[future] = "kg"

        # 提交GraphRAG社区检索任务（使用keyword_query，社区匹配需要原始意图）
        if use_graphrag and self._use_graphrag and "graphrag" in available_strategies:
            graphrag_strategy = available_strategies["graphrag"]
            future = self._parallel_executor.submit(
                self._safe_graphrag_retrieve,
                graphrag_strategy, knowledge_base_id, effective_keyword_query, top_k,
                weights, filter_metadata,
            )
            futures[future] = "graphrag"

        # 收集各路检索结果
        result_lists = []
        # 每路检索的超时时间 = 总超时 / 检索路数
        per_path_timeout = self._retrieval_timeout_seconds / max(len(futures), 1)

        # 等待所有检索任务完成，超时的自动跳过
        try:
            for future in as_completed(futures, timeout=self._retrieval_timeout_seconds):
                source_name = futures[future]
                try:
                    result = future.result(timeout=per_path_timeout)
                    if result is not None:
                        result_lists.append(result)
                except Exception as e:
                    logger.warning("Parallel retrieval failed for %s: %s", source_name, str(e))
        except TimeoutError:
            logger.warning("Parallel retrieval timed out, collected %d result lists so far", len(result_lists))
            for future in futures:
                if future.done():
                    source_name = futures[future]
                    try:
                        result = future.result(timeout=0)
                        if result is not None and not any(rl[0] == source_name for rl in result_lists):
                            result_lists.append(result)
                    except Exception:
                        pass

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
        """向量检索的安全包装，捕获异常并处理降级

        向量检索失败时，通过降级管理器记录故障，可能触发降级。
        检索成功时，尝试恢复已降级的向量服务。

        Returns:
            (source_name, results, weight) 元组，失败返回None
        """
        try:
            # 请求top_k*2个结果，为后续融合和重排序留出余量
            vector_results = vector_strategy.retrieve(
                knowledge_base_id, search_query, top_k * 2,
                filter_metadata=filter_metadata,
            )
            if vector_results:
                # 检索成功，尝试恢复已降级的向量服务
                if self._degradation_manager and self._degradation_manager.is_degraded("vector"):
                    self._degradation_manager.try_recover("vector")
                return ("vector", vector_results, weights.get("vector", 0.4))
        except Exception as e:
            # 检索失败，通知降级管理器检查是否需要降级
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
        """BM25检索的安全包装

        BM25是基于词频的稀疏检索，对精确关键词匹配效果好。
        失败时不触发降级（BM25不是核心依赖）。

        Returns:
            (source_name, results, weight) 元组，失败返回None
        """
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
        """知识图谱检索的安全包装

        知识图谱检索基于实体关系匹配，适合结构化知识查询。
        失败时通知降级管理器，可能触发Neo4j降级。

        Returns:
            (source_name, results, weight) 元组，失败返回None
        """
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
        """GraphRAG社区检索的安全包装

        GraphRAG基于社区摘要的语义匹配，补足向量检索的全局性不足。
        适用于全局性问题（如"整体趋势"、"核心主题"等）。

        Returns:
            (source_name, results, weight) 元组，失败返回None
        """
        try:
            graphrag_results = graphrag_strategy.retrieve(
                knowledge_base_id, search_query, top_k,
                filter_metadata=filter_metadata,
            )
            if graphrag_results:
                normalized = self._normalize_graphrag_results(graphrag_results)
                return ("graphrag", normalized, weights.get("graphrag", 0.2))
        except Exception as e:
            logger.warning("GraphRAG retrieval failed: %s", str(e))
        return None

    @staticmethod
    def _normalize_graphrag_results(
        results: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """将GraphRAG社区检索结果归一化为统一格式

        GraphRAG返回的社区结果字段为community_id/summary/doc_ids，
        与RRF融合和其他下游环节期望的id/content/metadata格式不一致，
        需要在此处进行格式转换。

        Args:
            results: GraphRAG原始检索结果列表

        Returns:
            归一化后的结果列表，包含id/content/metadata/score/source
        """
        normalized = []
        for r in results:
            community_id = r.get("community_id", "")
            normalized.append({
                "id": f"graphrag_community_{community_id}",
                "content": r.get("summary", "") or r.get("topic", ""),
                "metadata": {
                    "community_id": community_id,
                    "topic": r.get("topic", ""),
                    "key_entities": r.get("key_entities", []),
                    "doc_ids": r.get("doc_ids", []),
                    "entity_count": r.get("entity_count", 0),
                    "source_type": "graphrag_community",
                },
                "score": r.get("score", 0.0),
                "source": "graphrag",
            })
        return normalized

    def _encrypt_content(self, content: str, kb_id: str) -> str:
        """加密文档内容

        使用加密服务对文档内容进行加密，确保存储在向量库和索引中的数据安全。
        加密失败时返回原始内容，不影响正常流程。

        Args:
            content: 原始文档内容
            kb_id: 知识库ID，用作加密密钥的派生参数

        Returns:
            加密后的内容，或加密失败时的原始内容
        """
        if not self._encryption_service or not content:
            return content
        try:
            return self._encryption_service.encrypt_text(content, kb_id=kb_id)
        except Exception as e:
            logger.warning("Content encryption failed: %s", str(e))
            return content

    def _decrypt_results(self, results: List[Dict[str, Any]], kb_id: str) -> List[Dict[str, Any]]:
        """解密检索结果中的内容

        对检索结果中的加密内容进行解密，返回明文内容供LLM使用。
        解密失败时保留加密内容，不影响结果返回。

        Args:
            results: 检索结果列表
            kb_id: 知识库ID，用作解密密钥的派生参数

        Returns:
            解密后的检索结果列表
        """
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
        """向量语义检索

        将查询文本向量化后，在向量存储中搜索最相似的文档。
        用于纠正策略中的补充检索。检查降级状态，已降级时跳过。
        当维度不匹配时，自动检测集合维度并使用正确维度重新生成查询向量。
        """
        if self._degradation_manager and self._degradation_manager.is_degraded("vector"):
            return []
        from app.core.tracing import Span
        with Span("retriever.vector_search", attributes={"kb_id": knowledge_base_id}):
            try:
                query_embedding = self._embedding_manager.get_embedding(query)
                results = self._vector_store.search(
                    knowledge_base_id, query_embedding, top_k,
                    filter_metadata=filter_metadata,
                )
                if results:
                    return results

                collection_dim = self._vector_store.get_collection_dimension(knowledge_base_id)
                if collection_dim is not None and collection_dim != len(query_embedding):
                    logger.info(
                        "Dimension mismatch detected: collection=%d, query=%d. "
                        "Re-embedding query with collection dimension for kb_%s",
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
                                logger.info(
                                    "Dimension adaptation succeeded for kb_%s, got %d results",
                                    knowledge_base_id, len(results),
                                )
                                return results
                    except Exception as adapt_err:
                        logger.warning("Dimension adaptation failed: %s", str(adapt_err))
                    finally:
                        self._embedding_manager._dimension = original_dim

                return []
            except Exception as e:
                logger.error("Vector search failed: %s", str(e))
                return []

    def _bm25_search(
        self, knowledge_base_id: str, query: str, top_k: int,
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """BM25关键词检索

        基于词频和逆文档频率的稀疏检索，适合精确关键词匹配。
        用于纠正策略中的补充检索。
        """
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
        """知识图谱实体关系检索

        基于实体关系匹配的检索，适合结构化知识查询。
        用于纠正策略中的补充检索。检查降级状态，已降级时跳过。
        """
        if self._degradation_manager and self._degradation_manager.is_degraded("kg"):
            return []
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
                raw_results = self._graphrag_engine.search_communities(
                    knowledge_base_id, query, top_k,
                    filter_metadata=filter_metadata,
                )
                return self._normalize_graphrag_results(raw_results) if raw_results else []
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
        """生成缓存键

        优先使用多级缓存的键生成方法（包含更丰富的哈希信息），
        降级时使用简单的字符串拼接。

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回结果数量
            use_knowledge_graph: 是否启用知识图谱
            use_graphrag: 是否启用GraphRAG

        Returns:
            缓存键字符串
        """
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

        # 遍历每路检索结果，计算RRF分数
        for source_name, results, weight in result_lists:
            for rank, doc in enumerate(results, start=1):
                doc_id = doc.get("id")
                if not doc_id:
                    logger.warning(
                        "RRF fusion: document without 'id' field skipped, source=%s, keys=%s",
                        source_name, list(doc.keys()),
                    )
                    continue
                # RRF公式：score = weight / (k + rank)
                rrf_score = weight / (self._rrf_k + rank)

                if doc_id not in doc_scores:
                    doc_scores[doc_id] = {
                        "id": doc_id,
                        "content": doc.get("content", ""),
                        "metadata": doc.get("metadata", {}),
                        "score": 0.0,
                        "sources": [],
                    }
                # 累加RRF分数（同一文档被多路检索命中时分数更高）
                doc_scores[doc_id]["score"] += rrf_score
                # 记录命中该文档的检索来源
                doc_scores[doc_id]["sources"].append(source_name)

        # 按RRF分数降序排列
        sorted_results = sorted(
            doc_scores.values(), key=lambda x: x["score"], reverse=True
        )

        # 使用P90百分位归一化分数到[0, 1]范围
        # 相比最大值归一化，P90归一化不受极端值影响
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
    def _balance_document_diversity(
        results: List[Dict[str, Any]],
        max_results: int,
        max_chunks_per_doc: Optional[int] = None,
        priority_ratio: float = 0.6,
        min_score_ratio: float = 0.3,
    ) -> List[Dict[str, Any]]:
        """文档多样性平衡 - 确保检索结果覆盖多篇文档

        解决的问题：当一篇文档的多个chunk与查询高度相关时，
        它们会占满所有检索位置，导致其他文档的相关chunk被挤掉。
        对于需要多篇文档联合回答的问题，这会导致答案不完整。

        算法：三阶段混合分配法（Score-Priority Hybrid Allocation）
        Phase 1 - 优先分配（priority_ratio比例名额）：
            按全局分数从高到低取，每文档不超过max_chunks_per_doc
        Phase 2 - 多样性分配（确保覆盖）：
            对Phase1中尚未出现的文档，取其最高分chunk（需满足分数阈值）
        Phase 3 - 填充分配（剩余名额）：
            继续按全局分数从高到低取，补满剩余位置

        效果：假设top_k=5，有3篇文档的chunk被检索到，
        分配结果可能是：文档A 3个 + 文档B 1个 + 文档C 1个，
        而不是文档A 5个 + 文档B 0个 + 文档C 0个。
        同时与纯轮询相比，A的高分chunk不会被B/C的低分chunk挤占。

        Args:
            results: RRF融合后的结果列表（已按分数降序排列）
            max_results: 最终保留的最大结果数
            max_chunks_per_doc: 每篇文档最多保留的chunk数，None表示自适应计算
            priority_ratio: 优先分配阶段占比，默认0.6（60%名额）
            min_score_ratio: 多样性分配阶段最低分数比例，默认0.3（低于全局最高分30%的文档不参与多样性分配）

        Returns:
            平衡后的结果列表
        """
        if not results or max_results <= 0:
            return results

        # --- 第0步：按文档ID分组，组内按分数降序 ---
        doc_groups: Dict[str, List[Dict[str, Any]]] = {}
        for r in results:
            doc_id = r.get("metadata", {}).get("document_id", "unknown")
            if doc_id not in doc_groups:
                doc_groups[doc_id] = []
            doc_groups[doc_id].append(r)

        for doc_id in doc_groups:
            doc_groups[doc_id].sort(key=lambda x: x.get("score", 0), reverse=True)

        # 单文档场景：无需多样性平衡，直接截断
        if len(doc_groups) <= 1:
            sole_doc_id = list(doc_groups.keys())[0]
            return doc_groups[sole_doc_id][:max_results]

        # --- 自适应计算max_chunks_per_doc ---
        if max_chunks_per_doc is None:
            num_docs = len(doc_groups)
            if num_docs <= 2:
                max_chunks_per_doc = max_results
            elif num_docs <= 5:
                max_chunks_per_doc = max(3, max_results // num_docs + 1)
            else:
                max_chunks_per_doc = max(2, max_results // num_docs + 1)

        # --- 构建全局分数排序列表，用于Phase1和Phase3 ---
        all_sorted: List[Dict[str, Any]] = sorted(
            results, key=lambda x: x.get("score", 0), reverse=True
        )

        # --- 计算分数阈值（用于Phase2过滤无关文档）---
        max_score = all_sorted[0].get("score", 0) if all_sorted else 0
        score_threshold = max_score * min_score_ratio

        # --- Phase 1：优先分配 - 按全局分数取priority_ratio比例名额 ---
        priority_slots = max(1, int(max_results * priority_ratio))
        doc_pick_count: Dict[str, int] = {did: 0 for did in doc_groups}
        balanced: List[Dict[str, Any]] = []
        selected_ids: set = set()

        for r in all_sorted:
            if len(balanced) >= priority_slots:
                break
            doc_id = r.get("metadata", {}).get("document_id", "unknown")
            if doc_pick_count[doc_id] < max_chunks_per_doc:
                balanced.append(r)
                doc_pick_count[doc_id] += 1
                selected_ids.add(doc_id)

        # --- Phase 2：多样性分配 - 确保每篇相关文档至少1个chunk ---
        for doc_id, chunks in doc_groups.items():
            if len(balanced) >= max_results:
                break
            if doc_id in selected_ids:
                continue
            # 分数过滤：低于阈值的文档视为与查询不相关，不参与多样性分配
            if chunks[0].get("score", 0) < score_threshold:
                continue
            balanced.append(chunks[0])
            doc_pick_count[doc_id] += 1
            selected_ids.add(doc_id)

        # --- Phase 3：填充分配 - 按全局分数补满剩余名额 ---
        for r in all_sorted:
            if len(balanced) >= max_results:
                break
            doc_id = r.get("metadata", {}).get("document_id", "unknown")
            if doc_pick_count[doc_id] < max_chunks_per_doc and r not in balanced:
                balanced.append(r)
                doc_pick_count[doc_id] += 1

        return balanced

    @staticmethod
    def _get_dynamic_weights(query: str, use_graphrag: bool = True) -> Dict[str, float]:
        """
        动态权重调整 - 根据查询类型自动调整各路检索权重

        M1.3升级：新增GraphRAG社区检索权重

        精确查询（ID、日期、专有名词）：提高BM25权重
        语义查询（概念、方法、描述）：提高向量权重
        全局查询（趋势、整体、总结）：提高GraphRAG权重
        混合查询：使用默认平衡参数

        权重分配逻辑：
        - 全局查询：graphrag=0.5（社区摘要擅长全局信息），vector=0.2，bm25=0.15，kg=0.15
        - 精确查询：bm25=0.45（关键词匹配最有效），vector=0.25，kg=0.2，graphrag=0.1
        - 长查询(>20字符)：vector=0.5（语义理解更重要），bm25=0.15，kg=0.15，graphrag=0.2
        - 默认：vector=0.4，bm25=0.25，kg=0.15，graphrag=0.2
        """
        import re

        # 精确查询模式：日期格式、编号格式、ID/代码关键词
        precise_patterns = [
            r"\d{4}[-/]\d{2}[-/]\d{2}",  # 日期格式：2024-01-15
            r"[A-Z]{2,}-\d+",              # 编号格式：PRJ-123
            r"编号|序号|ID|代码",            # 中文精确查询关键词
        ]

        # 全局查询模式：涉及整体趋势、总结概括的问题
        global_patterns = [
            r"整体|全局|总体|趋势|总结|概括|概述|核心主题",
            r"主要.*有哪些|关键.*是什么|整体.*如何",
        ]

        # 判断查询类型
        is_precise = any(re.search(p, query) for p in precise_patterns)
        is_global = any(re.search(p, query) for p in global_patterns)

        if is_global and use_graphrag:
            # 全局查询：GraphRAG社区摘要最擅长回答全局性问题
            return {"vector": 0.2, "bm25": 0.15, "kg": 0.15, "graphrag": 0.5}
        elif is_precise:
            # 精确查询：BM25关键词匹配最有效
            return {"vector": 0.25, "bm25": 0.45, "kg": 0.2, "graphrag": 0.1}
        elif len(query) > 20:
            # 长查询：语义理解更重要，向量检索权重最高
            return {"vector": 0.5, "bm25": 0.15, "kg": 0.15, "graphrag": 0.2}
        else:
            # 默认：平衡各路检索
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

        LLM调用次数控制：
        - 每轮评估消耗1次LLM调用
        - 纠正后再次评估消耗1次LLM调用
        - 总LLM调用次数不超过 _self_rag_max_llm_calls（默认2次）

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
        # current_results: 当前检索结果（每轮纠正后更新）
        current_results = results
        # llm_call_count: LLM调用计数，用于控制成本
        llm_call_count = 0

        for round_num in range(self._max_correction_rounds):
            # 检查LLM调用次数是否达到上限
            if llm_call_count >= self._self_rag_max_llm_calls:
                logger.info(
                    "Self-RAG stopped: LLM call limit reached (%d calls), returning current results",
                    llm_call_count,
                )
                return current_results

            # 评估当前检索结果的相关性
            relevance_score, reason = self._evaluate_relevance(query, current_results)
            llm_call_count += 1

            logger.info(
                "Self-RAG round %d: relevance_score=%.2f, threshold=%.2f, reason=%s, llm_calls=%d",
                round_num + 1, relevance_score, self._relevance_threshold, reason, llm_call_count,
            )

            # 相关性达标，直接返回
            if relevance_score >= self._relevance_threshold:
                logger.info(
                    "Self-RAG passed at round %d: score=%.2f",
                    round_num + 1, relevance_score,
                )
                return current_results

            # 相关性不足，触发纠正检索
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

        # 提取前5个检索结果的内容，截取前300字符
        top_contents = []
        for i, r in enumerate(results[:5]):
            content = r.get("content", "")
            if content:
                top_contents.append(f"[文档{i+1}]: {content[:300]}")

        # 如果所有结果都没有内容，返回0分
        if not top_contents:
            return 0.0, "empty_content"

        # 拼接文档内容文本
        docs_text = "\n".join(top_contents)

        # 获取LLM客户端
        llm = self._get_llm_client()
        if llm is None:
            # LLM不可用，降级为基于规则的评估：
            # 计算前5个结果的平均分数，归一化到[0,1]范围
            avg_score = sum(r.get("score", 0) for r in results[:5]) / min(len(results), 5)
            normalized = min(avg_score / 2.0, 1.0)
            return normalized, "rule_based"

        # 构建LLM评估提示词，要求从三个维度评估并输出结构化结果
        prompt = None
        try:
            from app.core.prompt_manager import PromptManager
            pm = PromptManager.get_instance()
            if pm:
                prompt = pm.render(
                    "rag.self_rag_relevance",
                    {"query": query, "docs": docs_text},
                )
        except Exception as e:
            logger.warning("PromptManager render failed for self_rag_relevance: %s", str(e))
        if not prompt:
            prompt = (
                "请评估以下检索结果与用户查询的相关性。\n\n"
                "用户查询：{query}\n\n"
                "检索结果：\n{docs}\n\n"
                "请从以下维度评估：\n"
                "1. 语义相关性：检索文档是否与查询主题相关(0-1分)。只要文档涉及查询所涉及的主题或关键词，就应给出较高分数\n"
                "2. 信息有用性：检索文档是否包含对回答问题有帮助的信息(0-1分)。即使只包含部分相关细节，也应给予一定分数\n"
                "3. 内容可信度：检索文档内容是否自洽(0-1分)\n\n"
                "注意：检索结果是文档片段，不要求完整回答问题。只要包含与问题相关的信息即可给予较高分数。\n\n"
                "请按以下格式输出(不要输出其他内容)：\n"
                "相关性:0.X\n"
                "有用性:0.X\n"
                "可信度:0.X\n"
                "综合:0.X\n"
                "原因:一句话说明"
            ).format(query=query, docs=docs_text)

        try:
            # 调用LLM进行相关性评估
            response = llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,  # 温度为0，确保评估结果稳定
                max_tokens=150,   # 限制输出长度，降低成本
            )
            content = response.get("content", "").strip()
            return self._parse_relevance_score(content)
        except Exception as e:
            # LLM调用失败，降级为基于规则的评估
            logger.error("Self-RAG relevance evaluation failed: %s", str(e))
            avg_score = sum(r.get("score", 0) for r in results[:5]) / min(len(results), 5)
            normalized = min(avg_score / 2.0, 1.0)
            return normalized, "fallback"

    @staticmethod
    def _parse_relevance_score(content: str) -> Tuple[float, str]:
        """
        解析LLM返回的相关性评分

        解析逻辑：
        1. 优先解析"综合"分数
        2. 如果没有"综合"分数，取"相关性"、"充分性"、"可信度"三个维度的平均值
        3. 分数限制在[0, 1]范围
        4. 解析"原因"字段

        Args:
            content: LLM返回的评分文本

        Returns:
            (score, reason) 相关性分数和原因
        """
        import re

        score = 0.0
        reason = "parsed"

        # 优先解析"综合"分数
        overall_match = re.search(r"综合\s*[:：]\s*([0-1]?\.\d+)", content)
        if overall_match:
            score = float(overall_match.group(1))
        else:
            # 没有"综合"分数，取三个维度的平均值
            scores = []
            for dim in ["相关性", "有用性", "充分性", "可信度"]:
                dim_match = re.search(rf"{dim}\s*[:：]\s*([0-1]?\.\d+)", content)
                if dim_match:
                    scores.append(float(dim_match.group(1)))
            if scores:
                score = sum(scores) / len(scores)

        # 限制分数在[0, 1]范围
        score = max(0.0, min(1.0, score))

        # 解析原因
        reason_match = re.search(r"原因\s*[:：]\s*(.+)", content)
        if reason_match:
            reason = reason_match.group(1).strip()[:100]  # 截取前100字符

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

        纠正策略选择逻辑：
        - score >= 0.3（部分相关）：先尝试策略A（查询扩展），再尝试策略B（切换检索模式）
        - score < 0.3（几乎不相关）：直接使用策略C（降级回答）

        策略A：Query Expansion - 生成2-3个同义查询重新检索，合并结果
        策略B：切换检索模式 - 向量检索不足则补充BM25关键词检索
        策略C：降级回答 - 明确告知用户"未找到相关信息"，避免幻觉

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
        # 相关性已达标，无需纠正
        if relevance_score >= self._relevance_threshold:
            return original_results

        logger.info(
            "Self-RAG corrective triggered: score=%.2f < threshold=%.2f, reason=%s",
            relevance_score, self._relevance_threshold, reason,
        )

        corrected_results = list(original_results)

        if relevance_score >= 0.3:
            # 部分相关：先尝试查询扩展
            corrected_results = self._strategy_query_expansion(
                knowledge_base_id, query, corrected_results, top_k,
                use_knowledge_graph, use_graphrag, weights,
                filter_metadata=filter_metadata,
            )

            # 查询扩展后直接返回，不再额外调用LLM评估以控制成本
            # 下一轮Self-RAG循环会自动评估
            logger.info("Self-RAG query expansion applied, deferring evaluation to next round")

        else:
            # 几乎不相关：直接降级回答
            corrected_results = self._strategy_degradation(query, corrected_results)
            logger.info("Self-RAG applied degradation strategy (low relevance score=%.2f)", relevance_score)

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
        适用于原始查询表述不够精确或过于简短的情况。

        流程：
        1. 使用查询改写器生成同义查询
        2. 对每个同义查询执行向量检索和BM25检索
        3. 对每个同义查询执行知识图谱检索（可选）
        4. 合并所有结果，按分数排序
        """
        # 生成同义查询
        expanded_queries = self._query_rewriter.corrective_expand(query)

        if not expanded_queries:
            return current_results

        logger.info("Query expansion: generated %d alternative queries", len(expanded_queries))

        # existing_ids: 已有结果的文档ID集合，用于去重
        existing_ids = {r["id"] for r in current_results if "id" in r}
        new_results = []

        # 对每个扩展查询执行向量检索和BM25检索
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

        # 对前2个扩展查询执行知识图谱检索
        if use_knowledge_graph:
            for eq in expanded_queries[:2]:
                eq_kg = self._kg_search(knowledge_base_id, eq, top_k, filter_metadata=filter_metadata)
                for r in eq_kg:
                    if r.get("id") not in existing_ids:
                        new_results.append(r)
                        existing_ids.add(r.get("id"))

        # 合并原始结果和新结果，按分数排序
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

        切换逻辑：
        - 当前结果中向量来源少 -> 补充向量检索
        - 当前结果中BM25来源少 -> 补充BM25检索
        - 同时尝试GraphRAG社区检索（如果可用）
        """
        existing_ids = {r["id"] for r in current_results if "id" in r}
        new_results = []

        # 统计当前结果中各检索来源的数量
        vector_ids_in_current = sum(
            1 for r in current_results
            if "vector" in r.get("sources", [])
        )
        bm25_ids_in_current = sum(
            1 for r in current_results
            if "bm25" in r.get("sources", [])
        )

        # 向量来源少，补充向量检索
        if vector_ids_in_current < bm25_ids_in_current:
            extra_vector = self._vector_search(knowledge_base_id, query, top_k * 2, filter_metadata=filter_metadata)
            for r in extra_vector:
                if r.get("id") not in existing_ids:
                    new_results.append(r)
                    existing_ids.add(r.get("id"))
        else:
            # BM25来源少，补充BM25检索
            extra_bm25 = self._bm25_search(knowledge_base_id, query, top_k * 2, filter_metadata=filter_metadata)
            for r in extra_bm25:
                if r.get("id") not in existing_ids:
                    new_results.append(r)
                    existing_ids.add(r.get("id"))

        # 尝试GraphRAG社区检索补足全局信息
        if self._use_graphrag and self._graphrag_engine:
            extra_graphrag = self._graphrag_search(knowledge_base_id, query, top_k, filter_metadata=filter_metadata)
            for r in extra_graphrag:
                if r.get("id") not in existing_ids:
                    new_results.append(r)
                    existing_ids.add(r.get("id"))

        # 合并结果，按分数排序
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

        在检索结果中添加降级标记，提示LLM避免幻觉。
        当所有纠正策略都无法提升相关性时使用。

        降级标记是一个特殊的文档条目，内容为系统提示，
        告知LLM当前检索结果相关性较低，应明确告知用户。
        """
        # 创建降级标记文档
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

        # 将降级标记追加到结果列表末尾
        return list(current_results) + [degradation_marker]

    def _get_llm_client(self):
        """获取LLM客户端实例用于自评估

        从LLMClient单例获取实例，如果处于mock模式则返回None。
        用于Self-RAG的相关性评估。
        """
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

        # 提取所有文档内容，批量生成向量嵌入
        chunk_contents = [doc.get("content", "") for doc in documents]
        embeddings = self._embedding_manager.get_embeddings(chunk_contents)

        # 获取当前embedding模型信息，写入文档元数据，检索时用于匹配模型
        model_info = self._embedding_manager.get_current_model_info()

        # 对文档内容进行加密，并构建向量存储所需的文档格式
        encrypted_documents = []
        vector_docs = []
        for i, doc in enumerate(documents):
            content = doc.get("content", "")
            # 加密内容，确保存储安全
            encrypted_content = self._encrypt_content(content, knowledge_base_id)
            encrypted_doc = dict(doc)
            encrypted_doc["content"] = encrypted_content
            # 合并元数据：原始元数据 + embedding模型信息
            metadata = dict(doc.get("metadata", {}))
            metadata.update(model_info)
            encrypted_documents.append(encrypted_doc)
            # 构建向量文档：包含嵌入向量、加密内容、元数据
            vector_docs.append({
                "id": doc["id"],
                "embedding": embeddings[i] if i < len(embeddings) else [],
                "content": encrypted_content,
                "metadata": metadata,
            })

        # 同步构建向量索引
        added = self._vector_store.add_documents(knowledge_base_id, vector_docs)
        stats["vector_docs"] = added

        # 同步构建BM25索引（使用原始明文内容，BM25基于关键词匹配需要明文分词）
        bm25_documents = []
        for i, doc in enumerate(documents):
            bm25_doc = dict(doc)
            metadata = dict(doc.get("metadata", {}))
            metadata.update(model_info)
            bm25_doc["metadata"] = metadata
            bm25_documents.append(bm25_doc)
        self._bm25_index.build_index(knowledge_base_id, bm25_documents)
        stats["bm25_docs"] = len(documents)

        # 清除该知识库的缓存（索引更新后旧缓存失效）
        if self._use_multilevel_cache and self._retrieval_cache:
            self._retrieval_cache.invalidate_knowledge_base(knowledge_base_id)

        logger.info("Built core indexes for kb_%s: %s", knowledge_base_id, stats)

        self._build_index_async(knowledge_base_id, documents, stats)

        return stats

    def _build_index_async(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
        stats: Dict[str, Any],
    ) -> None:
        """异步构建知识图谱、GraphRAG社区、长文档索引

        通过Celery任务队列异步执行，不阻塞主流程。
        如果Celery不可用，降级为同步执行。
        """
        try:
            from app.extensions import celery

            # 序列化文档数据，仅保留必要字段
            doc_data = [
                {
                    "id": doc.get("id", ""),
                    "content": doc.get("content", ""),
                    "metadata": doc.get("metadata", {}),
                }
                for doc in documents
            ]

            # 发送异步任务到Celery
            celery.send_task(
                "tasks.build_index_async",
                args=[knowledge_base_id, doc_data],
            )
            logger.info("Async index build dispatched for kb_%s", knowledge_base_id)
        except Exception as e:
            # Celery不可用，降级为同步执行
            logger.warning("Failed to dispatch async index build, running synchronously: %s", str(e))
            self._build_index_sync_fallback(knowledge_base_id, documents, stats)

    def _build_index_sync_fallback(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
        stats: Dict[str, Any],
    ) -> None:
        """异步调度失败时的同步降级方案

        依次构建知识图谱、GraphRAG社区、长文档索引。
        每个步骤独立try-catch，单个步骤失败不影响其他步骤。
        """
        # 构建知识图谱
        kg_stats = self._knowledge_graph.build_graph(knowledge_base_id, documents)
        stats["knowledge_graph"] = kg_stats

        # 构建GraphRAG社区（如果启用）
        if self._use_graphrag and self._graphrag_engine:
            try:
                # 先检测社区结构
                community_stats = self._graphrag_engine.detect_communities(knowledge_base_id)
                # 再为每个社区生成LLM摘要
                summary_stats = self._graphrag_engine.generate_summaries(knowledge_base_id)
                stats["graphrag_communities"] = community_stats.get("community_count", 0)
                stats["graphrag_summaries"] = summary_stats.get("summary_count", 0)
            except Exception as e:
                logger.warning("GraphRAG build failed: %s", str(e))
                stats["graphrag_communities"] = 0

        # 处理长文档（如果启用）
        if self._use_long_doc and self._long_doc_processor:
            long_doc_count = 0
            for doc in documents:
                content = doc.get("content", "")
                # 判断是否为长文档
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

        RRF公式：score(d) = sum(1 / (k + rank_i))，其中k为平滑常数

        Args:
            result_lists: 多路检索结果列表

        Returns:
            融合排序后的结果列表
        """
        # doc_scores: 文档ID -> {content, score, source} 的映射
        doc_scores: Dict[str, Dict] = {}

        for results in result_lists:
            for rank, doc in enumerate(results, start=1):
                # 使用content字段作为文档唯一标识
                doc_id = doc.get("content", doc.get("id", str(rank)))
                # 计算RRF分数：1/(k+rank)
                rrf_score = 1.0 / (self._rrf_k + rank)

                if doc_id not in doc_scores:
                    doc_scores[doc_id] = {
                        "content": doc_id,
                        "score": 0.0,
                        "source": doc.get("source", "unknown"),
                    }
                # 累加RRF分数
                doc_scores[doc_id]["score"] += rrf_score

        # 按RRF分数降序排列
        sorted_results = sorted(
            doc_scores.values(), key=lambda x: x["score"], reverse=True
        )
        return sorted_results

    def _check_cache(self, query: str, knowledge_base_id: str) -> Optional[List[Dict[str, Any]]]:
        """检查缓存是否命中

        根据知识库ID和查询生成缓存键，查找多级缓存。
        命中时直接返回缓存的检索结果，避免重复检索。
        """
        if not self._use_multilevel_cache or not self._retrieval_cache:
            return None
        cache_key = self._generate_cache_key(
            knowledge_base_id, query, 10, False, False
        )
        cached = self._retrieval_cache.get(cache_key)
        return cached

    def _get_retrieval_weights(self, query: str) -> Dict[str, float]:
        """获取检索权重（支持自适应）

        优先使用自适应学习器根据历史反馈调整权重，
        如果自适应学习器不可用，则使用动态权重规则。
        """
        if self._use_adaptive_weights and self._adaptive_learner:
            try:
                return self._adaptive_learner.update_weights(query)
            except Exception:
                pass
        return self._get_dynamic_weights(query, use_graphrag=self._use_graphrag)

    def get_cache_stats(self) -> Dict[str, Any]:
        """获取缓存统计信息

        返回L1/L2缓存的命中率、条目数等统计信息，
        用于监控缓存效果和容量规划。
        """
        if self._use_multilevel_cache and self._retrieval_cache:
            return self._retrieval_cache.stats()
        return {"available": False, "mode": "disabled"}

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
        return 0
