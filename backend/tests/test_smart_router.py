"""
SmartRouter 单元测试

覆盖意图路由决策、RAG路径、Agent路径、闲聊路径、降级标记
"""

from unittest.mock import MagicMock, patch

import pytest


def _create_router(mock_retriever=None, mock_llm=None, mock_agent_graph=None):
    """创建用于测试的SmartRouter实例"""
    from app.core.smart_router import SmartRouter

    if mock_retriever is None:
        mock_retriever = MagicMock()
        mock_retriever.retrieve.return_value = [
            {"id": "1", "content": "检索结果1", "score": 0.9, "source": "vector"},
            {"id": "2", "content": "检索结果2", "score": 0.8, "source": "bm25"},
        ]

    if mock_llm is None:
        mock_llm = MagicMock()
        mock_llm.chat.return_value = {
            "content": "这是AI助手的回答",
            "total_tokens": 50,
        }

    with patch("app.core.smart_router.AgentGraph") as mock_agent_cls, \
         patch("app.core.smart_router.IntentDetector") as mock_detector_cls, \
         patch("app.core.smart_router.AgentToolRegistry"):

        mock_agent_instance = MagicMock()
        mock_agent_instance.run.return_value = {
            "response": "Agent执行结果",
            "route_type": "agent",
            "sources": [],
        }
        mock_agent_cls.return_value = mock_agent_instance

        mock_tool_registry = MagicMock()

        router = SmartRouter(
            llm=mock_llm,
            retriever=mock_retriever,
            tool_registry=mock_tool_registry,
        )

    if mock_agent_graph is not None:
        router._agent_graph = mock_agent_graph

    return router


class TestSmartRouterRouting:
    """测试路由决策"""

    def test_rag_route(self):
        """测试知识问答路由"""
        from app.core.intent_detector import IntentType

        mock_retriever = MagicMock()
        mock_retriever.retrieve.return_value = [
            {"id": "1", "content": "检索结果1", "score": 0.9, "source": "vector"},
        ]

        mock_llm = MagicMock()
        mock_llm.chat.return_value = {
            "content": "机器学习是AI的子领域",
            "total_tokens": 50,
        }

        with patch("app.core.smart_router.IntentDetector") as mock_detector:
            mock_detector.detect.return_value = (IntentType.KNOWLEDGE_QA, {})
            mock_detector.set_llm_client = MagicMock()

            router = _create_router(mock_retriever, mock_llm)

            result = router.route("什么是机器学习", knowledge_base_id="kb_001")

            assert result["route_type"] == "rag"
            assert "response" in result
            assert "trace_id" in result

    def test_chitchat_route(self):
        """测试闲聊路由"""
        from app.core.intent_detector import IntentType

        mock_llm = MagicMock()
        mock_llm.chat.return_value = {
            "content": "你好！有什么可以帮你的？",
            "total_tokens": 20,
        }

        with patch("app.core.smart_router.IntentDetector") as mock_detector:
            mock_detector.detect.return_value = (IntentType.CHITCHAT, {})
            mock_detector.set_llm_client = MagicMock()

            router = _create_router(mock_llm=mock_llm)

            result = router.route("你好")

            assert result["route_type"] == "chitchat"
            assert "trace_id" in result

    def test_agent_route(self):
        """测试Agent工具调用路由"""
        from app.core.intent_detector import IntentType

        mock_llm = MagicMock()
        mock_agent = MagicMock()
        mock_agent.run.return_value = {
            "response": "搜索结果",
            "route_type": "agent",
            "sources": [],
        }

        with patch("app.core.smart_router.IntentDetector") as mock_detector:
            mock_detector.detect.return_value = (IntentType.TOOL_CALL, {"tool": "search"})
            mock_detector.set_llm_client = MagicMock()

            router = _create_router(mock_llm=mock_llm, mock_agent_graph=mock_agent)

            result = router.route("帮我搜索最新的AI论文")

            assert result["route_type"] == "agent"
            assert "trace_id" in result

    def test_unknown_route_defaults_to_rag(self):
        """测试未知意图默认走RAG路径"""
        from app.core.intent_detector import IntentType

        mock_retriever = MagicMock()
        mock_retriever.retrieve.return_value = [
            {"id": "1", "content": "检索结果1", "score": 0.9},
        ]

        mock_llm = MagicMock()
        mock_llm.chat.return_value = {
            "content": "这是默认回答",
            "total_tokens": 30,
        }

        with patch("app.core.smart_router.IntentDetector") as mock_detector:
            mock_detector.detect.return_value = (IntentType.UNKNOWN, {})
            mock_detector.set_llm_client = MagicMock()

            router = _create_router(mock_retriever, mock_llm)

            result = router.route("模糊的问题")

            assert result["route_type"] == "rag"


class TestDegradationMarker:
    """测试降级标记"""

    def test_filter_degradation_marker(self):
        """测试降级标记过滤"""
        from app.core.smart_router import SmartRouter

        results = [
            {"id": "1", "content": "正常结果", "score": 0.9},
            {"id": "degradation_marker", "content": "未找到直接相关的信息", "score": 0.1},
        ]

        has_degradation, filtered = SmartRouter._filter_degradation_marker(results)

        assert has_degradation is True
        assert len(filtered) == 1
        assert filtered[0]["id"] == "1"

    def test_no_degradation_marker(self):
        """测试无降级标记"""
        from app.core.smart_router import SmartRouter

        results = [
            {"id": "1", "content": "正常结果1", "score": 0.9},
            {"id": "2", "content": "正常结果2", "score": 0.8},
        ]

        has_degradation, filtered = SmartRouter._filter_degradation_marker(results)

        assert has_degradation is False
        assert len(filtered) == 2

    def test_all_degradation(self):
        """测试全部降级标记"""
        from app.core.smart_router import SmartRouter

        results = [
            {"id": "degradation_marker", "content": "未找到直接相关的信息", "score": 0.1},
        ]

        has_degradation, filtered = SmartRouter._filter_degradation_marker(results)

        assert has_degradation is True
        assert len(filtered) == 0

    def test_empty_results(self):
        """测试空结果"""
        from app.core.smart_router import SmartRouter

        has_degradation, filtered = SmartRouter._filter_degradation_marker([])

        assert has_degradation is False
        assert len(filtered) == 0
