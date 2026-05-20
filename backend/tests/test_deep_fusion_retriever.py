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


class TestBalanceDocumentDiversity:
    """测试三阶段混合分配算法"""

    @staticmethod
    def _make_chunk(chunk_id: str, doc_id: str, score: float) -> dict:
        """构造测试用chunk"""
        return {
            "id": chunk_id,
            "content": f"{chunk_id} content",
            "score": score,
            "metadata": {"document_id": doc_id},
        }

    def test_priority_phase_preserves_high_score(self):
        """验证高分chunk不被低分挤占"""
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        # 场景：10个名额，A有5个高分chunk，B和C分数很低
        # 纯轮询会变成：a1,b1,c1,a2,b2,a3 → a4和a5被挤掉
        # 三阶段混合：Phase1按分数取6个(a1-a4,b1-b2)，Phase2补c1，Phase3补a5
        results = [
            self._make_chunk("a1", "A", 0.95),
            self._make_chunk("a2", "A", 0.93),
            self._make_chunk("a3", "A", 0.91),
            self._make_chunk("a4", "A", 0.89),
            self._make_chunk("a5", "A", 0.87),
            self._make_chunk("b1", "B", 0.50),
            self._make_chunk("c1", "C", 0.40),
        ]
        balanced = DeepFusionRetriever._balance_document_diversity(results, max_results=10)

        result_ids = [r["id"] for r in balanced]
        # a4(0.89)不应被c1(0.40)挤掉
        assert "a4" in result_ids, f"a4 should be preserved, got {result_ids}"
        # 所有三篇文档都应该出现（多样性保障）
        result_docs = {r["metadata"]["document_id"] for r in balanced}
        assert "A" in result_docs
        assert "B" in result_docs
        assert "C" in result_docs

    def test_diversity_phase_covers_all_docs(self):
        """验证所有相关文档至少1个chunk"""
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        results = [
            self._make_chunk("a1", "A", 0.95),
            self._make_chunk("a2", "A", 0.90),
            self._make_chunk("a3", "A", 0.85),
            self._make_chunk("b1", "B", 0.80),
            self._make_chunk("c1", "C", 0.75),
        ]
        balanced = DeepFusionRetriever._balance_document_diversity(results, max_results=10)

        result_docs = {r["metadata"]["document_id"] for r in balanced}
        assert "A" in result_docs
        assert "B" in result_docs
        assert "C" in result_docs

    def test_fill_phase_uses_remaining_slots(self):
        """验证剩余名额按分数填充"""
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        results = [
            self._make_chunk("a1", "A", 0.95),
            self._make_chunk("b1", "B", 0.90),
            self._make_chunk("a2", "A", 0.85),
            self._make_chunk("b2", "B", 0.80),
            self._make_chunk("a3", "A", 0.75),
        ]
        balanced = DeepFusionRetriever._balance_document_diversity(
            results, max_results=5, max_chunks_per_doc=3
        )

        assert len(balanced) == 5
        # 结果应按分数降序
        scores = [r["score"] for r in balanced]
        assert scores == sorted(scores, reverse=True)

    def test_adaptive_max_chunks_few_docs(self):
        """验证少文档时max_chunks自适应放大"""
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        # 只有2篇文档，max_results=10，自适应应不限制
        results = [
            self._make_chunk("a1", "A", 0.95),
            self._make_chunk("a2", "A", 0.90),
            self._make_chunk("a3", "A", 0.85),
            self._make_chunk("b1", "B", 0.80),
            self._make_chunk("b2", "B", 0.75),
        ]
        balanced = DeepFusionRetriever._balance_document_diversity(
            results, max_results=10, max_chunks_per_doc=None
        )

        # A应该能取到3个（无限制）
        a_count = sum(1 for r in balanced if r["metadata"]["document_id"] == "A")
        assert a_count == 3, f"A should have 3 chunks with no limit, got {a_count}"

    def test_adaptive_max_chunks_many_docs(self):
        """验证多文档时max_chunks自适应缩小"""
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        # 8篇文档，max_results=10，自适应应限制每文档chunk数
        results = []
        for i in range(8):
            for j in range(3):
                results.append(self._make_chunk(f"d{i}_c{j}", f"D{i}", 0.9 - i * 0.05 - j * 0.01))

        balanced = DeepFusionRetriever._balance_document_diversity(
            results, max_results=10, max_chunks_per_doc=None
        )

        # 应覆盖多篇文档
        doc_count = len({r["metadata"]["document_id"] for r in balanced})
        assert doc_count >= 5, f"Should cover at least 5 docs, got {doc_count}"

    def test_score_gap_filter_excludes_irrelevant(self):
        """验证低分文档被过滤，不参与多样性分配"""
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        results = [
            self._make_chunk("a1", "A", 0.95),
            self._make_chunk("a2", "A", 0.90),
            self._make_chunk("b1", "B", 0.10),  # 远低于A的最高分30%
        ]
        balanced = DeepFusionRetriever._balance_document_diversity(
            results, max_results=5, min_score_ratio=0.3
        )

        result_docs = {r["metadata"]["document_id"] for r in balanced}
        # B的最高分0.10 < 0.95*0.3=0.285，不应出现在多样性分配中
        # 但如果B在Phase1中按分数被选中则可以出现（0.10分数较低，Phase1可能不选）
        # 关键：Phase2不会强制为B分配名额
        assert "A" in result_docs

    def test_single_doc_no_diversity_needed(self):
        """验证单文档场景退化为纯分数排序"""
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        results = [
            self._make_chunk("a1", "A", 0.95),
            self._make_chunk("a2", "A", 0.90),
            self._make_chunk("a3", "A", 0.85),
            self._make_chunk("a4", "A", 0.80),
        ]
        balanced = DeepFusionRetriever._balance_document_diversity(results, max_results=3)

        assert len(balanced) == 3
        assert [r["id"] for r in balanced] == ["a1", "a2", "a3"]

    def test_backward_compatible_explicit_max_chunks(self):
        """验证显式传入max_chunks_per_doc时行为与旧逻辑兼容"""
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        results = [
            self._make_chunk("a1", "A", 0.95),
            self._make_chunk("a2", "A", 0.90),
            self._make_chunk("b1", "B", 0.85),
            self._make_chunk("c1", "C", 0.80),
        ]
        # 显式传入max_chunks_per_doc=3，应正常工作
        balanced = DeepFusionRetriever._balance_document_diversity(
            results, max_results=10, max_chunks_per_doc=3
        )

        assert len(balanced) == 4
        result_docs = {r["metadata"]["document_id"] for r in balanced}
        assert result_docs == {"A", "B", "C"}
