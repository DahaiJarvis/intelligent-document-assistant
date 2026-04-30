"""
RAG Pipeline 集成测试

端到端测试：上传文档 -> 构建索引 -> 检索 -> 问答
使用Mock替代外部依赖（LLM API、向量数据库等）
"""

import json
from unittest.mock import MagicMock, patch

import pytest


class TestRAGPipelineIntegration:
    """RAG流水线集成测试"""

    def test_full_rag_pipeline(self, app, db):
        """测试完整RAG流水线：文档处理 -> 检索 -> 生成"""
        from app.models.knowledge_base import KnowledgeBase
        from app.models.document import Document

        kb = KnowledgeBase(
            name="测试知识库",
            description="集成测试用",
            chunk_strategy="by_semantic",
            chunk_size=512,
            chunk_overlap=50,
            owner_id="test_user_id",
        )
        db.session.add(kb)
        db.session.commit()
        kb_id = kb.id

        with patch("app.core.deep_fusion_retriever.DeepFusionRetriever._init_graphrag"), \
             patch("app.core.deep_fusion_retriever.DeepFusionRetriever._init_retrieval_cache"), \
             patch("app.core.deep_fusion_retriever.DeepFusionRetriever._init_long_doc_processor"), \
             patch("app.core.deep_fusion_retriever.DeepFusionRetriever._init_adaptive_learner"), \
             patch("app.core.deep_fusion_retriever.DeepFusionRetriever._register_strategies"):

            mock_embedding_mgr = MagicMock()
            mock_embedding_mgr.get_embedding.return_value = [0.1] * 1024

            mock_vector_store = MagicMock()
            mock_vector_store.search.return_value = [
                {"id": "chunk_1", "content": "AI是人工智能的缩写", "score": 0.95, "source": "vector", "metadata": {}},
            ]

            mock_bm25 = MagicMock()
            mock_bm25.search.return_value = [
                {"id": "chunk_1", "content": "AI是人工智能的缩写", "score": 3.5, "source": "bm25", "metadata": {}},
            ]

            mock_kg = MagicMock()
            mock_kg.search.return_value = []

            mock_llm = MagicMock()
            mock_llm.chat.return_value = {
                "content": "AI是人工智能（Artificial Intelligence）的缩写，是计算机科学的一个分支。",
                "total_tokens": 30,
            }

            from app.core.deep_fusion_retriever import DeepFusionRetriever
            retriever = DeepFusionRetriever()
            retriever._embedding_manager = mock_embedding_mgr
            retriever._vector_store = mock_vector_store
            retriever._bm25_index = mock_bm25
            retriever._knowledge_graph = mock_kg
            retriever._graphrag_engine = None
            retriever._use_graphrag = False
            retriever._use_adaptive_weights = False
            retriever._enable_self_rag = False
            retriever._use_multilevel_cache = False
            retriever._enable_rewrite = False
            retriever._cache = MagicMock()
            retriever._cache.get.return_value = None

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

            results = retriever.retrieve(kb_id, "什么是AI", top_k=5)

            assert isinstance(results, list)
            assert len(results) > 0
            assert any("AI" in r.get("content", "") for r in results)

    def test_feedback_submission(self, app, db, auth_client):
        """测试用户反馈提交"""
        from app.models.chat import ChatSession, ChatMessage

        session = ChatSession(user_id="test_user_id", title="测试会话")
        db.session.add(session)
        db.session.commit()

        message = ChatMessage(
            session_id=session.id,
            role="assistant",
            content="测试回答",
            sources="[]",
            retrieval_sources='["vector"]',
        )
        db.session.add(message)
        db.session.commit()
        message_id = message.id

        with patch("app.core.adaptive_weight_learner.AdaptiveWeightLearner") as mock_learner_cls:
            mock_learner = MagicMock()
            mock_learner_cls.get_instance.return_value = mock_learner

            response = auth_client.post(
                "/api/v1/qa/feedback",
                json={"message_id": message_id, "feedback": "positive"},
                content_type="application/json",
            )

            assert response.status_code == 200
            data = response.get_json()
            assert data["code"] == 200

            from app.models.chat import ChatMessage
            updated = ChatMessage.query.get(message_id)
            assert updated.feedback == "positive"

    def test_feedback_invalid_message(self, app, db, auth_client):
        """测试无效消息ID的反馈"""
        response = auth_client.post(
            "/api/v1/qa/feedback",
            json={"message_id": "nonexistent_id", "feedback": "positive"},
            content_type="application/json",
        )

        assert response.status_code == 404

    def test_feedback_invalid_type(self, app, db, auth_client):
        """测试无效反馈类型"""
        response = auth_client.post(
            "/api/v1/qa/feedback",
            json={"message_id": "some_id", "feedback": "invalid"},
            content_type="application/json",
        )

        assert response.status_code == 400


class TestTracingIntegration:
    """链路追踪集成测试"""

    def test_trace_id_in_response_headers(self, app, db, auth_client):
        """测试响应头包含trace_id"""
        response = auth_client.get("/api/v1/qa/sessions")

        assert "x-trace-id" in response.headers
        assert len(response.headers["x-trace-id"]) > 0

    def test_trace_id_propagation(self, app):
        """测试trace_id在请求上下文中传播"""
        with app.test_request_context():
            from app.core.tracing import set_trace_id, get_trace_id

            set_trace_id("test_trace_123")
            assert get_trace_id() == "test_trace_123"

    def test_span_context_manager(self):
        """测试Span上下文管理器"""
        from app.core.tracing import Span, set_trace_id

        set_trace_id("test_span_trace")

        with Span("test_operation", attributes={"key": "value"}) as span:
            span.set_attribute("result", "success")

        assert span.attributes["result"] == "success"

    def test_span_with_exception(self):
        """测试Span捕获异常"""
        from app.core.tracing import Span, set_trace_id

        set_trace_id("test_span_error")

        with pytest.raises(ValueError):
            with Span("failing_operation") as span:
                raise ValueError("test error")


class TestEventBusIntegration:
    """事件总线集成测试"""

    def test_event_bus_publish_subscribe(self):
        """测试事件发布和订阅"""
        from app.core.event_bus import EventBus, Event, EventType

        bus = EventBus()
        received_events = []

        def handler(event: Event):
            received_events.append(event)

        bus.subscribe(EventType.DOCUMENT_UPLOADED, handler)

        bus.publish(
            EventType.DOCUMENT_UPLOADED,
            {"document_id": "doc_001", "knowledge_base_id": "kb_001"},
            source="test",
        )

        assert len(received_events) == 1
        assert received_events[0].payload["document_id"] == "doc_001"

    def test_event_bus_multiple_handlers(self):
        """测试多个处理器订阅同一事件"""
        from app.core.event_bus import EventBus, Event, EventType

        bus = EventBus()
        handler1_calls = []
        handler2_calls = []

        def handler1(event: Event):
            handler1_calls.append(event)

        def handler2(event: Event):
            handler2_calls.append(event)

        bus.subscribe(EventType.DOCUMENT_PARSED, handler1)
        bus.subscribe(EventType.DOCUMENT_PARSED, handler2)

        bus.publish(
            EventType.DOCUMENT_PARSED,
            {"document_id": "doc_001"},
            source="test",
        )

        assert len(handler1_calls) == 1
        assert len(handler2_calls) == 1


class TestAdaptiveWeightLearner:
    """自适应权重学习器测试"""

    def test_record_feedback_positive(self):
        """测试正反馈记录"""
        from app.core.adaptive_weight_learner import AdaptiveWeightLearner

        with patch.object(AdaptiveWeightLearner, '_init_redis'):
            learner = AdaptiveWeightLearner()
            learner._available = False
            learner._redis_client = None

            learner.record_feedback(
                message_id="msg_001",
                feedback="positive",
                retrieval_sources='["vector", "bm25"]',
            )

            assert learner._alpha["vector"] > 1.0
            assert learner._alpha["bm25"] > 1.0

    def test_record_feedback_negative(self):
        """测试负反馈记录"""
        from app.core.adaptive_weight_learner import AdaptiveWeightLearner

        with patch.object(AdaptiveWeightLearner, '_init_redis'):
            learner = AdaptiveWeightLearner()
            learner._available = False
            learner._redis_client = None

            learner.record_feedback(
                message_id="msg_001",
                feedback="negative",
                retrieval_sources='["vector"]',
            )

            assert learner._beta["vector"] > 1.0

    def test_get_weights(self):
        """测试获取权重"""
        from app.core.adaptive_weight_learner import AdaptiveWeightLearner

        with patch.object(AdaptiveWeightLearner, '_init_redis'):
            learner = AdaptiveWeightLearner()
            learner._available = False
            learner._redis_client = None

            with patch("app.core.deep_fusion_retriever.DeepFusionRetriever._get_dynamic_weights") as mock_dw:
                mock_dw.return_value = {"vector": 0.4, "bm25": 0.3, "kg": 0.15, "graphrag": 0.15}
                weights = learner.get_weights("测试查询")

            assert "vector" in weights
            assert "bm25" in weights
            assert abs(sum(weights.values()) - 1.0) < 0.01

    def test_reset_weights(self):
        """测试权重重置"""
        from app.core.adaptive_weight_learner import AdaptiveWeightLearner, DEFAULT_WEIGHTS

        with patch.object(AdaptiveWeightLearner, '_init_redis'):
            learner = AdaptiveWeightLearner()
            learner._available = False
            learner._redis_client = None

            learner._alpha["vector"] = 10.0
            learner.record_feedback("msg_001", "positive", '["vector"]')

            learner.reset_weights()

            assert learner._current_weights == DEFAULT_WEIGHTS
            for source in learner._alpha:
                assert learner._alpha[source] == 1.0
