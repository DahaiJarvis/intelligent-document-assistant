"""
DeepFusionRetriever 单元测试

覆盖四路检索、RRF融合、缓存命中、Self-RAG自评估、自适应权重
"""

import json
from unittest.mock import MagicMock, patch

import pytest


def _make_mock_embedding_manager():
    manager = MagicMock()
    manager.get_embedding.return_value = [0.1] * 1024
    manager.get_embeddings_batch.return_value = [[0.1] * 1024] * 3
    return manager


def _make_mock_vector_store():
    store = MagicMock()
    store.search.return_value = [
        {"id": "v1", "content": "向量检索结果1", "score": 0.9, "source": "vector"},
        {"id": "v2", "content": "向量检索结果2", "score": 0.8, "source": "vector"},
    ]
    return store


def _make_mock_bm25_index():
    index = MagicMock()
    index.search.return_value = [
        {"id": "b1", "content": "BM25检索结果1", "score": 2.5, "source": "bm25"},
        {"id": "b2", "content": "BM25检索结果2", "score": 1.8, "source": "bm25"},
    ]
    return index


def _make_mock_knowledge_graph():
    kg = MagicMock()
    kg.search.return_value = [
        {"id": "k1", "content": "知识图谱检索结果1", "score": 0.7, "source": "kg"},
    ]
    return kg


def _create_retriever():
    """创建用于测试的DeepFusionRetriever实例"""
    from app.core.deep_fusion_retriever import DeepFusionRetriever

    with patch.object(DeepFusionRetriever, '_init_graphrag'), \
         patch.object(DeepFusionRetriever, '_init_retrieval_cache'), \
         patch.object(DeepFusionRetriever, '_init_long_doc_processor'), \
         patch.object(DeepFusionRetriever, '_init_adaptive_learner'), \
         patch.object(DeepFusionRetriever, '_register_strategies'):
        retriever = DeepFusionRetriever()

    retriever._embedding_manager = _make_mock_embedding_manager()
    retriever._vector_store = _make_mock_vector_store()
    retriever._bm25_index = _make_mock_bm25_index()
    retriever._knowledge_graph = _make_mock_knowledge_graph()
    retriever._graphrag_engine = None

    from app.core.retrieval_strategies import (
        StrategyRegistry,
        VectorRetrievalStrategy,
        BM25RetrievalStrategy,
        KGRetrievalStrategy,
    )
    StrategyRegistry.clear()
    StrategyRegistry.register(VectorRetrievalStrategy(
        vector_store=retriever._vector_store,
        embedding_manager=retriever._embedding_manager,
    ))
    StrategyRegistry.register(BM25RetrievalStrategy(
        bm25_index=retriever._bm25_index,
    ))
    StrategyRegistry.register(KGRetrievalStrategy(
        knowledge_graph=retriever._knowledge_graph,
    ))
    retriever._use_graphrag = False
    retriever._use_adaptive_weights = False
    retriever._enable_self_rag = False
    retriever._use_multilevel_cache = False
    retriever._enable_rewrite = False
    retriever._cache = MagicMock()
    retriever._cache.get.return_value = None
    return retriever


class TestReciprocalRankFusion:
    """测试RRF融合排序"""

    def test_rrf_fusion_basic(self):
        """测试基本RRF融合"""
        retriever = _create_retriever()

        result_lists = [
            ("vector", [{"id": "doc1", "content": "内容1", "score": 0.9}], 1.0),
            ("bm25", [{"id": "doc2", "content": "内容2", "score": 2.5}], 1.0),
        ]

        fused = retriever._reciprocal_rank_fusion(result_lists, top_k=5)

        assert len(fused) == 2
        assert all("score" in r for r in fused)
        assert fused[0]["score"] >= fused[1]["score"]

    def test_rrf_fusion_duplicate_docs(self):
        """测试同一文档出现在多路检索中时RRF分数叠加"""
        retriever = _create_retriever()

        result_lists = [
            ("vector", [{"id": "doc1", "content": "内容1", "score": 0.9}], 1.0),
            ("bm25", [{"id": "doc1", "content": "内容1", "score": 2.5}], 1.0),
        ]

        fused = retriever._reciprocal_rank_fusion(result_lists, top_k=5)

        assert len(fused) == 1
        assert fused[0]["score"] > 1.0 / (60 + 1)

    def test_rrf_fusion_weighted(self):
        """测试加权RRF融合"""
        retriever = _create_retriever()

        result_lists = [
            ("vector", [{"id": "doc1", "content": "内容1", "score": 0.9}], 2.0),
            ("bm25", [{"id": "doc2", "content": "内容2", "score": 2.5}], 0.5),
        ]

        fused = retriever._reciprocal_rank_fusion(result_lists, top_k=5)

        assert len(fused) == 2
        assert fused[0]["id"] == "doc1"

    def test_rrf_fusion_top_k(self):
        """测试top_k截断"""
        retriever = _create_retriever()

        docs = [{"id": f"doc{i}", "content": f"内容{i}", "score": 0.9 - i * 0.1} for i in range(10)]
        result_lists = [("vector", docs, 1.0)]

        fused = retriever._reciprocal_rank_fusion(result_lists, top_k=3)

        assert len(fused) == 3


class TestDynamicWeights:
    """测试动态权重计算"""

    def test_get_dynamic_weights_default(self):
        """测试默认权重"""
        retriever = _create_retriever()
        weights = retriever._get_dynamic_weights("测试查询", use_graphrag=True)

        assert "vector" in weights
        assert "bm25" in weights
        assert "kg" in weights
        assert "graphrag" in weights
        assert abs(sum(weights.values()) - 1.0) < 0.01

    def test_get_dynamic_weights_short_query(self):
        """测试短查询权重偏向关键词检索"""
        retriever = _create_retriever()
        short_weights = retriever._get_dynamic_weights("AI", use_graphrag=True)
        long_weights = retriever._get_dynamic_weights("人工智能在医疗领域的应用现状和发展趋势", use_graphrag=True)

        assert short_weights["bm25"] >= long_weights["bm25"]


class TestRetrieve:
    """测试检索主流程"""

    def test_retrieve_basic(self):
        """测试基本检索流程"""
        retriever = _create_retriever()

        results = retriever.retrieve("kb_001", "测试查询", top_k=5)

        assert isinstance(results, list)
        assert len(results) > 0
        retriever._vector_store.search.assert_called()

    def test_retrieve_cache_hit(self):
        """测试缓存命中"""
        retriever = _create_retriever()
        cached_results = [{"id": "cached1", "content": "缓存结果", "rrf_score": 0.5}]
        retriever._cache.get.return_value = cached_results

        results = retriever.retrieve("kb_001", "测试查询", top_k=5)

        assert results == cached_results

    def test_retrieve_with_custom_weights(self):
        """测试自定义权重"""
        retriever = _create_retriever()

        custom_weights = {"vector": 0.6, "bm25": 0.3, "kg": 0.05, "graphrag": 0.05}
        results = retriever.retrieve("kb_001", "测试查询", top_k=5, weights=custom_weights)

        assert isinstance(results, list)


class TestSelfRAG:
    """测试Self-RAG自评估和纠正"""

    def test_evaluate_relevance_sufficient(self):
        """测试检索结果相关性充足"""
        retriever = _create_retriever()

        mock_llm = MagicMock()
        mock_llm.chat.return_value = {
            "content": json.dumps({
                "relevance_score": 0.8,
                "reason": "检索结果与查询高度相关",
                "is_sufficient": True,
            }),
            "total_tokens": 100,
        }
        retriever._llm = mock_llm

        score, reason = retriever._evaluate_relevance(
            "什么是AI", [{"id": "1", "content": "AI是人工智能", "score": 0.9}]
        )

        assert score > 0
        assert isinstance(reason, str)

    def test_evaluate_relevance_insufficient(self):
        """测试检索结果相关性不足"""
        retriever = _create_retriever()

        mock_llm = MagicMock()
        mock_llm.chat.return_value = {
            "content": json.dumps({
                "relevance_score": 0.2,
                "reason": "检索结果与查询无关",
                "is_sufficient": False,
            }),
            "total_tokens": 50,
        }
        retriever._llm = mock_llm

        score, reason = retriever._evaluate_relevance(
            "量子计算原理", [{"id": "1", "content": "今天天气不错", "score": 0.1}]
        )

        assert score < 0.5
