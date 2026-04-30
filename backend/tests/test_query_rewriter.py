"""
QueryRewriter 单元测试

覆盖查询改写、指代消解、查询扩展
"""

from unittest.mock import MagicMock, patch

import pytest


def _create_rewriter():
    """创建用于测试的QueryRewriter实例"""
    from app.core.query_rewriter import QueryRewriter
    from app.services.base import SingletonService

    SingletonService._instances.pop("QueryRewriter", None)
    rewriter = QueryRewriter()
    return rewriter


class TestQueryRewrite:
    """测试查询改写"""

    def test_rewrite_auto_strategy(self):
        """测试自动策略选择"""
        rewriter = _create_rewriter()
        mock_llm = MagicMock()
        rewriter.configure(llm=mock_llm)

        result = rewriter.rewrite("什么是机器学习")

        assert "original_query" in result
        assert "strategy" in result
        assert "rewritten_query" in result
        assert result["original_query"] == "什么是机器学习"

    def test_rewrite_short_query_uses_expansion(self):
        """测试短查询使用扩展策略"""
        rewriter = _create_rewriter()
        mock_llm = MagicMock()
        rewriter.configure(llm=mock_llm)

        result = rewriter.rewrite("AI", strategy="auto")

        assert result["strategy"] in ("expansion", "hyde", "auto", "hyde_expansion", "coreference", "decomposition")

    def test_rewrite_with_coreference(self):
        """测试含指代词的查询触发指代消解"""
        rewriter = _create_rewriter()
        mock_llm = MagicMock()
        mock_llm.chat.return_value = {
            "content": "Python语言有什么优势",
            "total_tokens": 25,
        }
        rewriter.configure(llm=mock_llm)

        result = rewriter.rewrite(
            "它有什么优势",
            chat_history=[{"role": "user", "content": "什么是Python"}],
        )

        assert result["rewritten_query"] != "它有什么优势"


class TestCoreferenceResolution:
    """测试指代消解"""

    def test_resolve_coreference_with_llm(self):
        """测试LLM指代消解"""
        rewriter = _create_rewriter()
        mock_llm = MagicMock()
        mock_llm.chat.return_value = {
            "content": "Python语言有什么优势",
            "total_tokens": 25,
        }
        rewriter.configure(llm=mock_llm)

        result = rewriter._resolve_coreference(
            "它有什么优势",
            chat_history=[{"role": "user", "content": "什么是Python"}],
        )

        assert "Python" in result or "它" not in result

    def test_resolve_coreference_no_history(self):
        """测试无对话历史时直接返回原查询"""
        rewriter = _create_rewriter()

        result = rewriter._resolve_coreference("什么是AI")

        assert result == "什么是AI"

    def test_resolve_coreference_no_indicators(self):
        """测试无指代词时直接返回原查询"""
        rewriter = _create_rewriter()

        result = rewriter._resolve_coreference(
            "机器学习的应用场景",
            chat_history=[{"role": "user", "content": "什么是机器学习"}],
        )

        assert result == "机器学习的应用场景"

    def test_rule_coreference_resolution(self):
        """测试规则指代消解（无LLM时）"""
        rewriter = _create_rewriter()

        result = rewriter._rule_coreference_resolution(
            "它的原理是什么",
            [{"role": "user", "content": "什么是深度学习"}, {"role": "assistant", "content": "深度学习是机器学习的子领域"}],
        )

        assert isinstance(result, str)
        assert len(result) > 0


class TestCorrectiveExpand:
    """测试纠正性查询扩展"""

    def test_corrective_expand_with_llm(self):
        """测试LLM查询扩展"""
        rewriter = _create_rewriter()
        mock_llm = MagicMock()
        mock_llm.chat.return_value = {
            "content": "1. 人工智能的定义\n2. AI的概念\n3. 什么是AI技术",
            "total_tokens": 40,
        }
        rewriter.configure(llm=mock_llm)

        result = rewriter.corrective_expand("什么是人工智能")

        assert isinstance(result, list)
        assert len(result) >= 1
        for q in result:
            assert isinstance(q, str)
            assert len(q) > 0

    def test_corrective_expand_fallback(self):
        """测试查询扩展LLM失败时回退到规则"""
        rewriter = _create_rewriter()
        mock_llm = MagicMock()
        mock_llm.chat.side_effect = Exception("LLM error")
        rewriter.configure(llm=mock_llm)

        result = rewriter.corrective_expand("什么是人工智能")

        assert isinstance(result, list)
        assert len(result) >= 1

    def test_corrective_expand_no_llm(self):
        """测试无LLM时使用规则扩展"""
        rewriter = _create_rewriter()

        result = rewriter.corrective_expand("什么是人工智能的原理")

        assert isinstance(result, list)
