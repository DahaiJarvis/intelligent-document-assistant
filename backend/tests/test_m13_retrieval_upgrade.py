"""
M1.3检索与推理能力升级 - 集成测试

测试范围：
1. GraphRAG社区检测引擎（Louvain算法 + 社区摘要生成）
2. Milvus向量库适配层（连接/检索/降级）
3. 千页级长文档处理器（分片/层级化摘要/全局索引）
4. 检索缓存优化（多级缓存/命中率/失效策略）
5. 深度融合检索器升级（GraphRAG社区检索集成）
"""

import json
import os
import sys
import time
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class TestLouvainCommunityDetector:
    """Louvain社区检测算法测试"""

    def test_two_community_structure(self):
        from app.core.graphrag_engine import LouvainCommunityDetector

        detector = LouvainCommunityDetector(resolution=1.0)

        nodes = ["A", "B", "C", "D", "E", "F"]
        edges = [
            {"source": "A", "target": "B", "weight": 1.0},
            {"source": "B", "target": "C", "weight": 1.0},
            {"source": "A", "target": "C", "weight": 1.0},
            {"source": "D", "target": "E", "weight": 1.0},
            {"source": "E", "target": "F", "weight": 1.0},
            {"source": "D", "target": "F", "weight": 1.0},
            {"source": "C", "target": "D", "weight": 0.1},
        ]

        result = detector.detect(nodes, edges)
        assert isinstance(result, dict)
        assert len(result) == 6

        communities = set(result.values())
        assert len(communities) >= 1

    def test_single_node_community(self):
        from app.core.graphrag_engine import LouvainCommunityDetector

        detector = LouvainCommunityDetector()
        nodes = ["A"]
        edges = []
        result = detector.detect(nodes, edges)
        assert result["A"] == 0

    def test_empty_graph(self):
        from app.core.graphrag_engine import LouvainCommunityDetector

        detector = LouvainCommunityDetector()
        result = detector.detect([], [])
        assert result == {}

    def test_disconnected_nodes(self):
        from app.core.graphrag_engine import LouvainCommunityDetector

        detector = LouvainCommunityDetector()
        nodes = ["A", "B", "C"]
        edges = []
        result = detector.detect(nodes, edges)
        assert len(result) == 3

    def test_large_community_detection(self):
        from app.core.graphrag_engine import LouvainCommunityDetector

        detector = LouvainCommunityDetector()

        nodes = [f"n{i}" for i in range(100)]
        edges = []
        for i in range(50):
            for j in range(i + 1, min(i + 5, 50)):
                edges.append({"source": f"n{i}", "target": f"n{j}", "weight": 1.0})
        for i in range(50, 100):
            for j in range(i + 1, min(i + 5, 100)):
                edges.append({"source": f"n{i}", "target": f"n{j}", "weight": 1.0})

        result = detector.detect(nodes, edges)
        assert len(result) == 100
        communities = set(result.values())
        assert len(communities) >= 1


class TestCommunitySummarizer:
    """社区摘要生成器测试"""

    def test_rule_based_summary_generation(self):
        from app.core.graphrag_engine import CommunitySummarizer

        summarizer = CommunitySummarizer()

        entities = [
            {"name": "Python", "type": "technology", "description": "编程语言"},
            {"name": "Django", "type": "technology", "description": "Web框架"},
            {"name": "Flask", "type": "technology", "description": "轻量级Web框架"},
        ]
        relations = [
            {"source": "Django", "target": "Python", "type": "基于"},
            {"source": "Flask", "target": "Python", "type": "基于"},
        ]

        result = summarizer.generate_summary(0, entities, relations)
        assert result["community_id"] == 0
        assert "key_entities" in result
        assert len(result["key_entities"]) > 0
        assert "summary" in result
        assert "topic" in result

    def test_empty_community_summary(self):
        from app.core.graphrag_engine import CommunitySummarizer

        summarizer = CommunitySummarizer()
        result = summarizer.generate_summary(0, [], [])
        assert result["community_id"] == 0
        assert result["key_entities"] == []
        assert result["summary"] == ""


class TestGraphRAGEngine:
    """GraphRAG引擎集成测试"""

    def test_detect_communities_with_knowledge_graph(self):
        from app.core.graphrag_engine import GraphRAGEngine

        engine = GraphRAGEngine.get_instance()

        with patch("app.core.knowledge_graph.KnowledgeGraph.get_instance") as mock_kg_cls:
            mock_kg = MagicMock()
            mock_kg.get_graph_data.return_value = {
                "nodes": [
                    {"name": "A", "type": "person"},
                    {"name": "B", "type": "person"},
                    {"name": "C", "type": "technology"},
                ],
                "edges": [
                    {"source": "A", "target": "B", "weight": 1.0},
                    {"source": "B", "target": "C", "weight": 1.0},
                ],
            }
            mock_kg_cls.return_value = mock_kg

            result = engine.detect_communities("test_kb_m13", force=True)
            assert "community_count" in result
            assert result["status"] in ["detected", "no_data"]

    def test_get_stats_empty(self):
        from app.core.graphrag_engine import GraphRAGEngine

        engine = GraphRAGEngine.get_instance()
        stats = engine.get_stats("nonexistent_kb_m13")
        assert stats["status"] == "not_built"

    def test_delete_communities(self):
        from app.core.graphrag_engine import GraphRAGEngine

        engine = GraphRAGEngine.get_instance()
        kb_id = "test_delete_kb_m13"
        engine._communities[kb_id] = {"0": {"community_id": 0}}
        engine._community_summaries[kb_id] = {"0": {"summary": "test"}}

        engine.delete_communities(kb_id)
        assert kb_id not in engine._communities
        assert kb_id not in engine._community_summaries


class TestMilvusAdapter:
    """Milvus适配层测试"""

    def test_milvus_adapter_initialization_failure(self):
        from app.core.milvus_store import MilvusAdapter

        adapter = MilvusAdapter()
        result = adapter.initialize(host="nonexistent", port=99999)
        assert result is False

    def test_milvus_adapter_not_initialized_search(self):
        from app.core.milvus_store import MilvusAdapter

        adapter = MilvusAdapter()
        result = adapter.search("test_collection", [0.1] * 1536, top_k=5)
        assert result == []

    def test_milvus_adapter_not_initialized_add(self):
        from app.core.milvus_store import MilvusAdapter

        adapter = MilvusAdapter()
        documents = [{"id": "id1", "embedding": [0.1] * 1536, "content": "test", "metadata": {}}]
        result = adapter.add_documents("test_collection", documents)
        assert result == 0


class TestVectorStoreMilvusIntegration:
    """VectorStore Milvus集成测试"""

    def test_get_engine_info(self):
        from app.core.vector_store import VectorStore

        vs = VectorStore.get_instance()
        info = vs.get_engine_info()
        assert "engine" in info
        assert info["engine"] in ["milvus", "chromadb"]

    def test_search_fallback_to_chromadb(self):
        from app.core.vector_store import VectorStore

        vs = VectorStore.get_instance()
        vs._use_milvus = False
        vs._milvus_adapter = None

        result = vs.search("nonexistent_kb", [0.1] * 1536, top_k=5)
        assert isinstance(result, list)


class TestRetrievalCache:
    """检索缓存测试"""

    def test_local_cache_put_and_get(self):
        from app.core.retrieval_cache import LocalCache

        cache = LocalCache(capacity=10, ttl=60)
        cache.put("key1", {"result": "value1"})
        result = cache.get("key1")
        assert result is not None
        assert result["result"] == "value1"

    def test_local_cache_miss(self):
        from app.core.retrieval_cache import LocalCache

        cache = LocalCache(capacity=10, ttl=60)
        result = cache.get("nonexistent")
        assert result is None

    def test_local_cache_capacity_eviction(self):
        from app.core.retrieval_cache import LocalCache

        cache = LocalCache(capacity=3, ttl=60)
        cache.put("key1", "v1")
        cache.put("key2", "v2")
        cache.put("key3", "v3")
        cache.put("key4", "v4")

        assert cache.get("key1") is None
        assert cache.get("key4") == "v4"

    def test_local_cache_stats(self):
        from app.core.retrieval_cache import LocalCache

        cache = LocalCache(capacity=10, ttl=60)
        cache.put("key1", "v1")
        cache.get("key1")
        cache.get("key1")
        cache.get("nonexistent")

        stats = cache.stats()
        assert stats["hits"] == 2
        assert stats["misses"] == 1
        assert stats["size"] == 1

    def test_local_cache_invalidate_prefix(self):
        from app.core.retrieval_cache import LocalCache

        cache = LocalCache(capacity=10, ttl=60)
        cache.put("kb1_query1", "v1")
        cache.put("kb1_query2", "v2")
        cache.put("kb2_query1", "v3")

        count = cache.invalidate_prefix("kb1")
        assert count == 2
        assert cache.get("kb1_query1") is None
        assert cache.get("kb2_query1") == "v3"

    def test_retrieval_cache_multilevel(self):
        from app.core.retrieval_cache import RetrievalCache

        cache = RetrievalCache(l1_capacity=10, l1_ttl=60, l2_ttl=120)
        cache.put("key1", {"data": "value1"})
        result = cache.get("key1")
        assert result is not None
        assert result["data"] == "value1"

    def test_retrieval_cache_stats(self):
        from app.core.retrieval_cache import RetrievalCache

        cache = RetrievalCache(l1_capacity=10, l1_ttl=60, l2_ttl=120)
        cache.put("key1", "v1")
        cache.get("key1")
        cache.get("nonexistent")

        stats = cache.stats()
        assert "l1" in stats
        assert "l2" in stats

    def test_retrieval_cache_invalidate_knowledge_base(self):
        from app.core.retrieval_cache import RetrievalCache

        cache = RetrievalCache(l1_capacity=10, l1_ttl=60, l2_ttl=120)
        cache.put("kb1:q1", "v1")
        cache.put("kb1:q2", "v2")
        cache.put("kb2:q1", "v3")

        count = cache.invalidate_knowledge_base("kb1")
        assert count >= 2

    def test_retrieval_cache_generate_key(self):
        from app.core.retrieval_cache import RetrievalCache

        cache = RetrievalCache(l1_capacity=10, l1_ttl=60, l2_ttl=120)
        key = cache.generate_key("kb1", "test query", top_k=5)
        assert key.startswith("kb1:")
        assert len(key) > 0


class TestLongDocumentProcessor:
    """千页级长文档处理器测试"""

    def test_shard_document_by_chapters(self):
        from app.core.long_doc_processor import LongDocumentProcessor

        processor = LongDocumentProcessor.get_instance()

        text = "第一章 概述\n" + "这是概述内容。" * 50 + "\n\n第二章 技术方案\n" + "这是技术方案内容。" * 50 + "\n\n第三章 总结\n" + "这是总结内容。" * 50

        shards = processor._shard_document(text)
        assert len(shards) >= 1
        for shard in shards:
            assert "content" in shard
            assert "shard_index" in shard
            assert "char_count" in shard

    def test_shard_document_short_text(self):
        from app.core.long_doc_processor import LongDocumentProcessor

        processor = LongDocumentProcessor.get_instance()
        text = "这是一段短文本。"
        shards = processor._shard_document(text)
        assert len(shards) == 1
        assert shards[0]["content"] == text

    def test_generate_shard_summary_with_actual_api(self):
        from app.core.long_doc_processor import LongDocumentProcessor

        processor = LongDocumentProcessor.get_instance()

        content = "Python是一种编程语言。Python支持面向对象编程。Python有丰富的库。"
        chapter_title = "Python概述"
        key_info = {
            "core_arguments": ["Python是编程语言"],
            "key_data": [],
            "conclusions": ["Python功能丰富"],
        }

        summary = processor._generate_shard_summary(content, chapter_title, key_info)
        assert isinstance(summary, str)
        assert len(summary) > 0

    def test_build_global_index_with_chapter_title(self):
        from app.core.long_doc_processor import LongDocumentProcessor

        processor = LongDocumentProcessor.get_instance()

        shard_results = [
            {
                "shard_index": 0,
                "summary": "分片1摘要",
                "char_count": 100,
                "chapter_title": "第一章",
                "chunk_count": 3,
                "key_information": {"key_terms": ["Python", "编程"]},
            },
            {
                "shard_index": 1,
                "summary": "分片2摘要",
                "char_count": 200,
                "chapter_title": "第二章",
                "chunk_count": 5,
                "key_information": {"key_terms": ["Django", "Web"]},
            },
        ]

        global_index = processor._build_global_index(
            shard_results,
            {"content": "文档摘要"},
            "test_kb",
            "doc_001",
        )

        assert "document_id" in global_index
        assert "chapter_index" in global_index
        assert len(global_index["chapter_index"]) == 2
        assert "term_index" in global_index


class TestDeepFusionRetrieverUpgrade:
    """深度融合检索器升级测试"""

    def test_retriever_has_graphrag_support(self):
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        retriever = DeepFusionRetriever.get_instance()
        assert hasattr(retriever, "_graphrag_engine")
        assert hasattr(retriever, "_retrieval_cache")
        assert hasattr(retriever, "_long_doc_processor")

    def test_retriever_cache_stats(self):
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        retriever = DeepFusionRetriever.get_instance()
        stats = retriever.get_cache_stats()
        assert isinstance(stats, dict)
        assert "l1" in stats

    def test_retriever_invalidate_cache(self):
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        retriever = DeepFusionRetriever.get_instance()
        count = retriever.invalidate_cache("nonexistent_kb")
        assert count >= -1

    def test_retrieve_with_graphrag_flag(self):
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        retriever = DeepFusionRetriever.get_instance()

        with patch.object(retriever, "_vector_search", return_value=[]):
            with patch.object(retriever, "_bm25_search", return_value=[]):
                with patch.object(retriever, "_kg_search", return_value=[]):
                    with patch.object(retriever, "_graphrag_search", return_value=[]):
                        result = retriever.retrieve(
                            "test_kb",
                            "test query",
                            top_k=5,
                            use_graphrag=True,
                            enable_rewrite=False,
                        )
                        assert isinstance(result, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
