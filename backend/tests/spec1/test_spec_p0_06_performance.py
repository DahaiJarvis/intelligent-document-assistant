"""
SPEC-P0-06: 性能基线指标建立 - TDD测试

测试目标:
1. 向量检索预过滤
2. Embedding批量计算
3. LLM并发控制
4. Gunicorn Worker配置
5. Prometheus性能指标

TDD阶段: Red
"""

import time
import threading
import pytest
from unittest.mock import MagicMock, patch, PropertyMock
from typing import Dict, Any, List


# ============================================================
# 1. 向量检索预过滤测试
# ============================================================

class TestVectorStorePreFilter:
    """测试向量检索预过滤优化"""

    @pytest.fixture
    def mock_milvus_collection(self):
        collection = MagicMock()
        return collection

    def test_search_with_knowledge_base_filter(self, mock_milvus_collection):
        """检索时应传入knowledge_base_id过滤表达式"""
        from app.core.vector_store import VectorStore

        store = VectorStore.__new__(VectorStore)
        store._use_milvus = True
        store._milvus_adapter = MagicMock()
        store._milvus_adapter.search.return_value = [
            {"id": "1", "content": "test", "score": 0.9}
        ]

        store.search(
            query_embedding=[0.1] * 1024,
            knowledge_base_id="kb_001",
            top_k=10,
        )

        call_args = store._milvus_adapter.search.call_args
        assert call_args is not None
        if call_args[1]:
            kwargs = call_args[1]
            filter_expr = kwargs.get("filter_expr") or kwargs.get("expr")
        else:
            args = call_args[0]
            filter_expr = args[3] if len(args) > 3 else None
        assert filter_expr is not None
        assert "kb_001" in str(filter_expr)

    def test_search_with_document_id_filter(self):
        """检索时应支持document_id过滤"""
        from app.core.vector_store import VectorStore

        store = VectorStore.__new__(VectorStore)
        store._use_milvus = True
        store._milvus_adapter = MagicMock()
        store._milvus_adapter.search.return_value = []

        store.search(
            query_embedding=[0.1] * 1024,
            knowledge_base_id="kb_001",
            document_ids=["doc_001", "doc_002"],
            top_k=10,
        )

        call_args = store._milvus_adapter.search.call_args
        assert call_args is not None

    def test_search_without_filter_backward_compatible(self):
        """无过滤条件时应向后兼容"""
        from app.core.vector_store import VectorStore

        store = VectorStore.__new__(VectorStore)
        store._use_milvus = False
        store._client = MagicMock()
        store._collections = {}
        store._embedding_dimension = 1024

        mock_collection = MagicMock()
        mock_collection.query.return_value = []
        store._client.get_or_create_collection.return_value = mock_collection

        result = store.search(
            query_embedding=[0.1] * 1024,
            top_k=10,
        )
        assert isinstance(result, list)


# ============================================================
# 2. Embedding批量计算测试
# ============================================================

class TestEmbeddingBatch:
    """测试Embedding批量计算"""

    def test_batch_embedding_called(self):
        """应调用批量Embedding接口"""
        from app.core.embedding_manager import EmbeddingManager

        manager = EmbeddingManager.__new__(EmbeddingManager)
        manager._embedding_service = MagicMock()
        manager._embedding_service.embed_batch.return_value = [
            [0.1] * 1024 for _ in range(3)
        ]

        texts = ["文本1", "文本2", "文本3"]
        result = manager.embed_batch(texts)

        manager._embedding_service.embed_batch.assert_called_once_with(texts)
        assert len(result) == 3

    def test_batch_embedding_respects_max_batch_size(self):
        """批量Embedding应遵守最大批次大小"""
        from app.core.embedding_manager import EmbeddingManager

        manager = EmbeddingManager.__new__(EmbeddingManager)
        manager._embedding_service = MagicMock()
        manager._embedding_service.embed_batch.return_value = [
            [0.1] * 1024 for _ in range(25)
        ]

        texts = [f"文本{i}" for i in range(50)]
        result = manager.embed_batch(texts)

        assert manager._embedding_service.embed_batch.call_count == 2

    def test_batch_embedding_empty_list(self):
        """空列表应返回空结果"""
        from app.core.embedding_manager import EmbeddingManager

        manager = EmbeddingManager.__new__(EmbeddingManager)
        manager._embedding_service = MagicMock()

        result = manager.embed_batch([])
        assert result == []
        manager._embedding_service.embed_batch.assert_not_called()

    def test_single_text_uses_batch_interface(self):
        """单条文本也应使用批量接口"""
        from app.core.embedding_manager import EmbeddingManager

        manager = EmbeddingManager.__new__(EmbeddingManager)
        manager._embedding_service = MagicMock()
        manager._embedding_service.embed_batch.return_value = [[0.1] * 1024]

        result = manager.embed_batch(["单条文本"])
        manager._embedding_service.embed_batch.assert_called_once_with(["单条文本"])
        assert len(result) == 1


# ============================================================
# 3. LLM并发控制测试
# ============================================================

class TestLLMConcurrencyLimiter:
    """测试LLM并发控制器"""

    def test_acquire_within_limit(self):
        """并发数内应获取许可"""
        from app.core.llm_concurrency_limiter import LLMConcurrencyLimiter

        limiter = LLMConcurrencyLimiter(max_concurrent=5, max_queue=10)
        assert limiter.acquire(timeout=1.0) is True

    def test_release_and_reacquire(self):
        """释放后应可重新获取"""
        from app.core.llm_concurrency_limiter import LLMConcurrencyLimiter

        limiter = LLMConcurrencyLimiter(max_concurrent=1, max_queue=10)
        assert limiter.acquire(timeout=1.0) is True
        limiter.release()
        assert limiter.acquire(timeout=1.0) is True
        limiter.release()

    def test_concurrent_limit_enforcement(self):
        """超过并发限制应排队等待"""
        from app.core.llm_concurrency_limiter import LLMConcurrencyLimiter

        limiter = LLMConcurrencyLimiter(max_concurrent=2, max_queue=5)

        acquired = []
        for _ in range(2):
            acquired.append(limiter.acquire(timeout=0.1))

        assert all(acquired)

        result = limiter.acquire(timeout=0.1)
        assert result is False

        limiter.release()
        limiter.release()

    def test_stats_reporting(self):
        """应正确报告并发统计"""
        from app.core.llm_concurrency_limiter import LLMConcurrencyLimiter

        limiter = LLMConcurrencyLimiter(max_concurrent=5, max_queue=10)
        limiter.acquire(timeout=1.0)
        limiter.acquire(timeout=1.0)

        stats = limiter.stats
        assert stats["active"] == 2

    def test_thread_safety(self):
        """并发控制器应线程安全"""
        from app.core.llm_concurrency_limiter import LLMConcurrencyLimiter

        limiter = LLMConcurrencyLimiter(max_concurrent=10, max_queue=50)
        errors = []
        acquired_count = 0
        lock = threading.Lock()

        def worker():
            nonlocal acquired_count
            try:
                if limiter.acquire(timeout=2.0):
                    with lock:
                        acquired_count += 1
                    time.sleep(0.01)
                    limiter.release()
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        assert acquired_count == 20


# ============================================================
# 4. Prometheus性能指标测试
# ============================================================

class TestPerformanceMetrics:
    """测试性能相关Prometheus指标"""

    def test_request_duration_histogram_exists(self):
        """应存在请求耗时直方图指标"""
        from app.core.metrics import REQUEST_DURATION_HISTOGRAM
        assert REQUEST_DURATION_HISTOGRAM is not None

    def test_llm_call_duration_histogram_exists(self):
        """应存在LLM调用耗时直方图指标"""
        from app.core.metrics import LLM_CALL_DURATION
        assert LLM_CALL_DURATION is not None

    def test_retrieval_duration_histogram_exists(self):
        """应存在检索耗时直方图指标"""
        from app.core.metrics import RETRIEVAL_DURATION
        assert RETRIEVAL_DURATION is not None

    def test_embedding_batch_size_histogram_exists(self):
        """应存在Embedding批量大小直方图指标"""
        from app.core.metrics import EMBEDDING_BATCH_SIZE
        assert EMBEDDING_BATCH_SIZE is not None

    def test_llm_concurrency_gauge_exists(self):
        """应存在LLM并发数仪表指标"""
        from app.core.metrics import LLM_CONCURRENCY_GAUGE
        assert LLM_CONCURRENCY_GAUGE is not None

    def test_request_duration_observe(self):
        """应能记录请求耗时"""
        from app.core.metrics import REQUEST_DURATION_HISTOGRAM
        REQUEST_DURATION_HISTOGRAM.observe(1.5, labels={"endpoint": "/api/v1/qa/ask", "method": "POST", "status_code": "200"})

    def test_llm_call_duration_observe(self):
        """应能记录LLM调用耗时"""
        from app.core.metrics import LLM_CALL_DURATION
        LLM_CALL_DURATION.observe(2.3, labels={"provider": "dashscope", "model": "qwen-plus"})

    def test_retrieval_duration_observe(self):
        """应能记录检索耗时"""
        from app.core.metrics import RETRIEVAL_DURATION
        RETRIEVAL_DURATION.observe(0.15, labels={"strategy": "vector", "knowledge_base_id": "kb_001"})

    def test_metrics_endpoint_uses_prometheus_client(self):
        """指标端点应使用prometheus_client标准库"""
        from app.core.metrics import generate_latest
        output = generate_latest()
        assert isinstance(output, (str, bytes))
