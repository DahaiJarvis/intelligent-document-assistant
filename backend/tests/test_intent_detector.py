import pytest
from app.core.intent_detector import IntentDetector, IntentType


class TestIntentDetector:
    """意图识别器测试 - 验证各类查询意图的分类准确性"""

    @pytest.mark.parametrize(
        "query,expected_intent",
        [
            ("你好", IntentType.CHITCHAT),
            ("hi", IntentType.CHITCHAT),
            ("hello", IntentType.CHITCHAT),
            ("谢谢", IntentType.CHITCHAT),
            ("再见", IntentType.CHITCHAT),
            ("你是谁", IntentType.CHITCHAT),
            ("早上好", IntentType.CHITCHAT),
        ],
    )
    def test_chitchat_detection(self, query, expected_intent):
        intent, info = IntentDetector.detect(query)
        assert intent == expected_intent, f"查询 '{query}' 应被识别为闲聊，实际为 {intent.value}"
        assert info["confidence"] >= 0.5

    @pytest.mark.parametrize(
        "query,expected_intent",
        [
            ("什么是机器学习", IntentType.KNOWLEDGE_QA),
            ("如何理解深度学习", IntentType.KNOWLEDGE_QA),
            ("为什么天空是蓝色的", IntentType.KNOWLEDGE_QA),
            ("介绍一下Python", IntentType.KNOWLEDGE_QA),
        ],
    )
    def test_knowledge_qa_detection(self, query, expected_intent):
        intent, info = IntentDetector.detect(query)
        assert intent == expected_intent, f"查询 '{query}' 应被识别为知识问答，实际为 {intent.value}"

    @pytest.mark.parametrize(
        "query,expected_intent",
        [
            ("今天天气怎么样", IntentType.TOOL_CALL),
            ("最近新闻", IntentType.TOOL_CALL),
            ("帮我查一下北京天气", IntentType.TOOL_CALL),
            ("搜索Python教程", IntentType.TOOL_CALL),
            ("查一下美元汇率", IntentType.TOOL_CALL),
        ],
    )
    def test_tool_call_detection(self, query, expected_intent):
        intent, info = IntentDetector.detect(query)
        assert intent == expected_intent, f"查询 '{query}' 应被识别为工具调用，实际为 {intent.value}"
        assert "tool_name" in info

    def test_empty_query_returns_unknown(self):
        intent, info = IntentDetector.detect("")
        assert intent == IntentType.UNKNOWN
        assert info["confidence"] == 0.0

    def test_whitespace_query_returns_unknown(self):
        intent, info = IntentDetector.detect("   ")
        assert intent == IntentType.UNKNOWN

    def test_has_files_routes_to_knowledge(self):
        intent, info = IntentDetector.detect("分析一下", has_files=True)
        assert intent == IntentType.KNOWLEDGE_QA
        assert info["reason"] == "has_file_context"

    def test_document_pattern_routes_to_knowledge(self):
        intent, info = IntentDetector.detect("这个文件说了什么")
        assert intent == IntentType.KNOWLEDGE_QA

    def test_negative_tool_pattern_routes_to_knowledge(self):
        intent, info = IntentDetector.detect("什么是天气系统")
        assert intent == IntentType.KNOWLEDGE_QA
        assert info["reason"] == "knowledge_negative_tool"

    def test_tool_call_contains_tool_name(self):
        intent, info = IntentDetector.detect("今天天气怎么样")
        assert intent == IntentType.TOOL_CALL
        assert info.get("tool_name") is not None

    def test_crm_keyword_detection(self):
        intent, info = IntentDetector.detect("查一下订单状态")
        assert intent == IntentType.TOOL_CALL
        assert info.get("tool_name") == "crm_sales"

    def test_oa_keyword_detection(self):
        intent, info = IntentDetector.detect("我昨天打卡了吗")
        assert intent == IntentType.TOOL_CALL

    def test_short_non_question_is_chitchat(self):
        intent, info = IntentDetector.detect("好的")
        assert intent == IntentType.CHITCHAT

    def test_multi_step_detection(self):
        intent, info = IntentDetector.detect("帮我搜索新闻然后翻译成中文")
        assert intent == IntentType.TOOL_CALL

    def test_confidence_values(self):
        _, info = IntentDetector.detect("你好")
        assert 0.0 <= info["confidence"] <= 1.0

        _, info = IntentDetector.detect("什么是机器学习")
        assert 0.0 <= info["confidence"] <= 1.0

    def test_default_to_knowledge_qa(self):
        intent, info = IntentDetector.detect("这段文字的含义是什么以及它如何影响我们的日常生活")
        assert intent == IntentType.KNOWLEDGE_QA
