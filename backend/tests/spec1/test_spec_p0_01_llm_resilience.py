"""
SPEC-P0-01: LLM调用重试+超时+熔断机制 - TDD测试

测试目标:
1. LLM异常层次结构正确
2. CircuitBreaker状态机转换正确
3. LLMClient集成重试/超时/熔断
4. 生产环境配置强制校验
5. Provider健康检查

TDD阶段: Red - 所有测试预期失败，待实现后变绿
"""

import time
import threading
import pytest
from unittest.mock import MagicMock, patch, PropertyMock


# ============================================================
# 1. LLM异常层次结构测试
# ============================================================

class TestLLMExceptions:
    """测试LLM专用异常层次结构"""

    def test_llm_error_base_exception(self):
        """LLMError应继承自Exception"""
        from app.core.llm_exceptions import LLMError
        assert issubclass(LLMError, Exception)

    def test_timeout_error_is_retryable(self):
        """LLMTimeoutError应为可重试异常"""
        from app.core.llm_exceptions import LLMTimeoutError, is_retryable
        error = LLMTimeoutError("request timed out")
        assert is_retryable(error) is True

    def test_rate_limit_error_is_retryable(self):
        """LLMRateLimitError应为可重试异常"""
        from app.core.llm_exceptions import LLMRateLimitError, is_retryable
        error = LLMRateLimitError("rate limited")
        assert is_retryable(error) is True

    def test_server_error_is_retryable(self):
        """LLMServerError应为可重试异常"""
        from app.core.llm_exceptions import LLMServerError, is_retryable
        error = LLMServerError("internal server error")
        assert is_retryable(error) is True

    def test_auth_error_not_retryable(self):
        """LLMAuthError应为不可重试异常"""
        from app.core.llm_exceptions import LLMAuthError, is_retryable
        error = LLMAuthError("invalid api key")
        assert is_retryable(error) is False

    def test_validation_error_not_retryable(self):
        """LLMValidationError应为不可重试异常"""
        from app.core.llm_exceptions import LLMValidationError, is_retryable
        error = LLMValidationError("invalid parameter")
        assert is_retryable(error) is False

    def test_generic_exception_not_retryable(self):
        """普通Exception应为不可重试"""
        from app.core.llm_exceptions import is_retryable
        assert is_retryable(Exception("unknown")) is False

    def test_exception_hierarchy(self):
        """所有LLM异常应继承自LLMError"""
        from app.core.llm_exceptions import (
            LLMError, LLMTimeoutError, LLMRateLimitError,
            LLMServerError, LLMAuthError, LLMValidationError
        )
        assert issubclass(LLMTimeoutError, LLMError)
        assert issubclass(LLMRateLimitError, LLMError)
        assert issubclass(LLMServerError, LLMError)
        assert issubclass(LLMAuthError, LLMError)
        assert issubclass(LLMValidationError, LLMError)


# ============================================================
# 2. CircuitBreaker状态机测试
# ============================================================

class TestCircuitBreaker:
    """测试熔断器状态机"""

    def test_initial_state_is_closed(self):
        """初始状态应为closed"""
        from app.core.circuit_breaker import CircuitBreaker
        cb = CircuitBreaker(failure_threshold=5, recovery_timeout=30.0)
        assert cb.state == "closed"

    def test_closed_to_open_after_threshold(self):
        """连续失败达到阈值后应转为open"""
        from app.core.circuit_breaker import CircuitBreaker
        cb = CircuitBreaker(failure_threshold=3, recovery_timeout=30.0)
        cb.record_failure()
        cb.record_failure()
        cb.record_failure()
        assert cb.state == "open"

    def test_not_open_before_threshold(self):
        """未达到阈值前应保持closed"""
        from app.core.circuit_breaker import CircuitBreaker
        cb = CircuitBreaker(failure_threshold=5, recovery_timeout=30.0)
        for _ in range(4):
            cb.record_failure()
        assert cb.state == "closed"

    def test_success_resets_failure_count(self):
        """成功调用应重置失败计数"""
        from app.core.circuit_breaker import CircuitBreaker
        cb = CircuitBreaker(failure_threshold=3, recovery_timeout=30.0)
        cb.record_failure()
        cb.record_failure()
        cb.record_success()
        cb.record_failure()
        cb.record_failure()
        assert cb.state == "closed"

    def test_open_state_rejects_calls(self):
        """open状态应拒绝调用"""
        from app.core.circuit_breaker import CircuitBreaker, CircuitBreakerOpenError
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=30.0)
        cb.record_failure()
        with pytest.raises(CircuitBreakerOpenError):
            cb.call(lambda: "hello")

    def test_open_to_half_open_after_timeout(self):
        """open状态超时后应转为half_open"""
        from app.core.circuit_breaker import CircuitBreaker
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.1)
        cb.record_failure()
        assert cb.state == "open"
        time.sleep(0.15)
        assert cb.state == "half_open"

    def test_half_open_success_recovers(self):
        """half_open状态探测成功应恢复为closed"""
        from app.core.circuit_breaker import CircuitBreaker
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.1)
        cb.record_failure()
        time.sleep(0.15)
        assert cb.state == "half_open"
        cb.record_success()
        assert cb.state == "closed"

    def test_half_open_failure_back_to_open(self):
        """half_open状态探测失败应回到open"""
        from app.core.circuit_breaker import CircuitBreaker
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.1)
        cb.record_failure()
        time.sleep(0.15)
        assert cb.state == "half_open"
        cb.record_failure()
        assert cb.state == "open"

    def test_call_passes_through_in_closed(self):
        """closed状态应正常执行调用"""
        from app.core.circuit_breaker import CircuitBreaker
        cb = CircuitBreaker(failure_threshold=5, recovery_timeout=30.0)
        result = cb.call(lambda: 42)
        assert result == 42

    def test_call_records_success(self):
        """call成功应记录为成功"""
        from app.core.circuit_breaker import CircuitBreaker
        cb = CircuitBreaker(failure_threshold=5, recovery_timeout=30.0)
        cb.call(lambda: "ok")
        assert cb.state == "closed"

    def test_call_records_failure(self):
        """call异常应记录为失败"""
        from app.core.circuit_breaker import CircuitBreaker
        cb = CircuitBreaker(failure_threshold=3, recovery_timeout=30.0)

        def failing_func():
            raise ValueError("boom")

        for _ in range(3):
            with pytest.raises(ValueError):
                cb.call(failing_func)
        assert cb.state == "open"

    def test_thread_safety(self):
        """熔断器应线程安全"""
        from app.core.circuit_breaker import CircuitBreaker
        cb = CircuitBreaker(failure_threshold=100, recovery_timeout=30.0)
        errors = []

        def worker():
            try:
                for _ in range(100):
                    cb.call(lambda: 1)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        assert cb.state == "closed"


# ============================================================
# 3. LLMClient重试测试
# ============================================================

class TestLLMClientRetry:
    """测试LLMClient重试机制"""

    @patch("app.core.llm_client.LLMClient._try_configure_from_app")
    def test_retry_on_timeout(self, mock_configure):
        """网络超时应自动重试"""
        from app.core.llm_client import LLMClient
        from app.core.llm_exceptions import LLMTimeoutError

        client = LLMClient()
        client._mock_mode = False
        client._configured = True

        mock_provider = MagicMock()
        mock_provider.chat.side_effect = LLMTimeoutError("timeout")
        client._provider = mock_provider

        with pytest.raises(LLMTimeoutError):
            client.chat([{"role": "user", "content": "hello"}])

        assert mock_provider.chat.call_count == 3

    @patch("app.core.llm_client.LLMClient._try_configure_from_app")
    def test_retry_on_rate_limit(self, mock_configure):
        """429限流应自动重试"""
        from app.core.llm_client import LLMClient
        from app.core.llm_exceptions import LLMRateLimitError

        client = LLMClient()
        client._mock_mode = False
        client._configured = True

        mock_provider = MagicMock()
        mock_provider.chat.side_effect = [
            LLMRateLimitError("rate limited"),
            LLMRateLimitError("rate limited"),
            {"content": "success", "total_tokens": 10, "error": None}
        ]
        client._provider = mock_provider

        result = client.chat([{"role": "user", "content": "hello"}])
        assert result["content"] == "success"
        assert mock_provider.chat.call_count == 3

    @patch("app.core.llm_client.LLMClient._try_configure_from_app")
    def test_no_retry_on_auth_error(self, mock_configure):
        """认证失败不应重试"""
        from app.core.llm_client import LLMClient
        from app.core.llm_exceptions import LLMAuthError

        client = LLMClient()
        client._mock_mode = False
        client._configured = True

        mock_provider = MagicMock()
        mock_provider.chat.side_effect = LLMAuthError("invalid key")
        client._provider = mock_provider

        with pytest.raises(LLMAuthError):
            client.chat([{"role": "user", "content": "hello"}])

        assert mock_provider.chat.call_count == 1


# ============================================================
# 4. LLMClient超时测试
# ============================================================

class TestLLMClientTimeout:
    """测试LLMClient超时控制"""

    @patch("app.core.llm_client.LLMClient._try_configure_from_app")
    def test_sync_chat_timeout(self, mock_configure):
        """同步chat超时30秒应触发LLMTimeoutError"""
        from app.core.llm_client import LLMClient
        from app.core.llm_exceptions import LLMTimeoutError

        client = LLMClient()
        client._mock_mode = False
        client._configured = True

        mock_provider = MagicMock()
        mock_provider.chat.side_effect = LLMTimeoutError("timeout after 30s")
        client._provider = mock_provider

        with pytest.raises(LLMTimeoutError):
            client.chat([{"role": "user", "content": "hello"}])

    @patch("app.core.llm_client.LLMClient._try_configure_from_app")
    def test_stream_chat_timeout(self, mock_configure):
        """流式chat_stream首token超时15秒应触发LLMTimeoutError"""
        from app.core.llm_client import LLMClient
        from app.core.llm_exceptions import LLMTimeoutError

        client = LLMClient()
        client._mock_mode = False
        client._configured = True

        mock_provider = MagicMock()
        mock_provider.chat_stream.side_effect = LLMTimeoutError("first token timeout")
        client._provider = mock_provider

        with pytest.raises(LLMTimeoutError):
            list(client.chat_stream([{"role": "user", "content": "hello"}]))


# ============================================================
# 5. 生产环境配置校验测试
# ============================================================

class TestProductionConfigValidation:
    """测试生产环境配置强制校验"""

    @patch.dict("os.environ", {"FLASK_ENV": "production"})
    def test_production_without_api_key_raises(self):
        """生产环境API Key缺失应抛出异常"""
        from app.core.llm_client import LLMClient

        mock_app = MagicMock()
        mock_app.config.get.side_effect = lambda key, default="": {
            "DASHSCOPE_API_KEY": "",
            "DASHSCOPE_MODEL_NAME": "qwen-plus",
            "LLM_PROVIDER": "dashscope",
        }.get(key, default)

        with patch("flask.current_app", mock_app):
            client = LLMClient()
            with pytest.raises(RuntimeError, match="API Key"):
                client._try_configure_from_app()

    @patch.dict("os.environ", {"FLASK_ENV": "development"})
    def test_dev_without_api_key_enters_mock(self):
        """开发环境API Key缺失应进入Mock模式"""
        from app.core.llm_client import LLMClient

        mock_app = MagicMock()
        mock_app.config.get.side_effect = lambda key, default="": {
            "DASHSCOPE_API_KEY": "",
            "DASHSCOPE_MODEL_NAME": "qwen-plus",
            "LLM_PROVIDER": "dashscope",
        }.get(key, default)

        with patch("flask.current_app", mock_app):
            client = LLMClient()
            client._try_configure_from_app()
            assert client._mock_mode is True


# ============================================================
# 6. Provider健康检查测试
# ============================================================

class TestProviderHealthCheck:
    """测试Provider健康检查"""

    @patch("app.core.llm_client.LLMClient._try_configure_from_app")
    def test_health_check_healthy_provider(self, mock_configure):
        """健康Provider应返回healthy=True"""
        from app.core.llm_client import LLMClient

        client = LLMClient()
        client._mock_mode = False
        client._configured = True

        mock_provider = MagicMock()
        mock_provider.get_model_info.return_value = {
            "provider": "dashscope",
            "model": "qwen-plus",
            "max_context": 131072,
            "supports_streaming": True,
        }
        client._provider = mock_provider

        result = client.health_check()
        assert "primary" in result
        assert result["primary"]["healthy"] is True

    @patch("app.core.llm_client.LLMClient._try_configure_from_app")
    def test_health_check_unhealthy_provider(self, mock_configure):
        """不健康Provider应返回healthy=False"""
        from app.core.llm_client import LLMClient

        client = LLMClient()
        client._mock_mode = False
        client._configured = True

        mock_provider = MagicMock()
        mock_provider.get_model_info.side_effect = Exception("connection refused")
        client._provider = mock_provider

        result = client.health_check()
        assert result["primary"]["healthy"] is False

    @patch("app.core.llm_client.LLMClient._try_configure_from_app")
    def test_health_check_includes_circuit_breaker_state(self, mock_configure):
        """健康检查应包含熔断器状态"""
        from app.core.llm_client import LLMClient

        client = LLMClient()
        client._mock_mode = False
        client._configured = True

        mock_provider = MagicMock()
        mock_provider.get_model_info.return_value = {
            "provider": "dashscope", "model": "qwen-plus",
            "max_context": 131072, "supports_streaming": True,
        }
        client._provider = mock_provider

        result = client.health_check()
        assert "circuit_breakers" in result
