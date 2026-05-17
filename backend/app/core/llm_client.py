"""
LLM客户端模块

本模块统一封装大语言模型调用接口，支持多供应商和降级容灾。

核心职责：
1. 多供应商支持：DashScope/OpenAI/Claude/Ollama
2. 流式输出：支持SSE协议的流式内容生成
3. 错误处理：自动重试和降级策略
4. Token统计：记录每次调用的Token消耗
5. 缓存优化：对相同查询缓存结果
6. 降级容灾：主Provider失败时自动切换备用Provider
7. 重试机制：可重试异常自动重试（指数退避）
8. 超时控制：同步30s/流式首token 15s
9. 熔断保护：连续失败自动熔断

配置示例（环境变量）：
    LLM_PROVIDER=dashscope          # 主供应商
    LLM_MODEL=qwen-plus             # 模型名称
    LLM_API_KEY=sk-xxx              # API Key
    LLM_FALLBACK_PROVIDER=openai    # 备用供应商
"""

import json
import os
import time
from typing import Any, Dict, Generator, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger
from app.utils.cache import LRUCache
from app.utils.helpers import cooperative_sleep, exponential_backoff_with_jitter


class LLMClient(SingletonService):
    """
    LLM客户端 - 统一封装大语言模型调用接口

    核心职责：
    1. 多供应商支持：通过Provider抽象层支持DashScope/OpenAI/Claude/Ollama
    2. 流式输出：支持SSE协议的流式内容生成
    3. 错误处理：自动重试和降级策略
    4. Token统计：记录每次调用的Token消耗
    5. 缓存优化：对相同查询缓存结果
    6. 降级容灾：主Provider失败时自动切换备用Provider
    7. 重试机制：可重试异常自动重试(指数退避)
    8. 超时控制：同步30s/流式首token 15s
    9. 熔断保护：连续失败自动熔断

    设计模式：单例模式，避免重复创建连接

    配置示例（环境变量）：
        LLM_PROVIDER=dashscope          # 主供应商
        LLM_FALLBACK_PROVIDERS=openai   # 备用供应商（逗号分隔）
        DASHSCOPE_API_KEY=sk-xxx
        OPENAI_API_KEY=sk-xxx
    """

    DEFAULT_MAX_RETRIES = 3
    DEFAULT_SYNC_TIMEOUT = 30.0
    DEFAULT_STREAM_FIRST_TOKEN_TIMEOUT = 15.0
    DEFAULT_RETRY_BASE_DELAY = 1.0

    def initialize(self):
        self._api_key = ""
        self._model_name = "qwen-plus"
        self._provider_type = "dashscope"
        self._provider = None
        self._last_provider_id: Optional[int] = None
        self._cache = LRUCache(capacity=512, ttl=300)
        self._request_count = 0
        self._total_tokens = 0
        self._cache_hits = 0
        self._cache_misses = 0
        self._mock_mode = False
        self._configured = False
        self._max_retries = self.DEFAULT_MAX_RETRIES
        self._sync_timeout = self.DEFAULT_SYNC_TIMEOUT
        self._stream_first_token_timeout = self.DEFAULT_STREAM_FIRST_TOKEN_TIMEOUT
        self._retry_base_delay = self.DEFAULT_RETRY_BASE_DELAY
        self._circuit_breakers: Dict[str, Any] = {}
        self._audit_logger = None
        self._concurrency_limiter = None
        self._init_audit_logger()
        self._init_concurrency_limiter()
        self._try_configure_from_app()
        logger.info("LLMClient initialized with provider: %s, model: %s, mock_mode: %s",
                     self._provider_type, self._model_name, self._mock_mode)

    def _init_audit_logger(self) -> None:
        """初始化LLM审计日志"""
        try:
            from app.core.llm_audit_logger import LLMAuditLogger
            self._audit_logger = LLMAuditLogger()
        except Exception as e:
            logger.warning("Failed to init LLMAuditLogger: %s", str(e))
            self._audit_logger = None

    def _init_concurrency_limiter(self) -> None:
        """初始化LLM并发控制器"""
        try:
            from app.core.llm_concurrency_limiter import LLMConcurrencyLimiter
            max_concurrent = int(os.environ.get("LLM_MAX_CONCURRENT", "10"))
            self._concurrency_limiter = LLMConcurrencyLimiter(max_concurrent=max_concurrent)
        except Exception as e:
            logger.warning("Failed to init LLMConcurrencyLimiter: %s", str(e))
            self._concurrency_limiter = None

    def _try_configure_from_app(self) -> None:
        try:
            from flask import current_app
            api_key = current_app.config.get("DASHSCOPE_API_KEY", "")
            model_name = current_app.config.get("DASHSCOPE_MODEL_NAME", "qwen-plus")
            provider_type = current_app.config.get("LLM_PROVIDER", "dashscope")

            is_production = os.environ.get("FLASK_ENV") == "production"

            if api_key or provider_type in ("ollama",):
                self._api_key = api_key
                self._model_name = model_name
                self._provider_type = provider_type
                self._mock_mode = False
                self._configured = True
                self._init_provider(current_app)
                logger.info("LLMClient configured from Flask app config, provider: %s, model: %s",
                            self._provider_type, self._model_name)
            elif is_production:
                raise RuntimeError(
                    "API Key must be configured in production environment. "
                    "Set DASHSCOPE_API_KEY or corresponding provider key."
                )
            else:
                self._mock_mode = True
                self._configured = True
                logger.warning("API_KEY not configured, using mock mode")
        except RuntimeError:
            raise
        except Exception:
            logger.warning("Flask app context not available during LLMClient init, will configure on first call")
            self._mock_mode = True
            self._configured = False

    def _init_provider(self, app_or_config) -> None:
        """
        初始化LLM Provider实例

        根据配置创建主Provider和备用Provider，
        如果配置了备用Provider则使用FallbackLLMProvider包装。

        Args:
            app_or_config: Flask应用实例或配置字典
        """
        from app.core.llm_providers import LLMProviderFactory, FallbackLLMProvider

        if hasattr(app_or_config, "config"):
            config = app_or_config.config
        elif isinstance(app_or_config, dict):
            config = app_or_config
        else:
            config = {}

        primary_config = self._build_provider_config(self._provider_type, config)
        primary = LLMProviderFactory.create(**primary_config)

        fallback_configs = config.get("LLM_FALLBACK_PROVIDERS", "")
        if fallback_configs:
            fallbacks = []
            for fb_type in fallback_configs.split(","):
                fb_type = fb_type.strip()
                if fb_type and fb_type != self._provider_type:
                    fb_config = self._build_provider_config(fb_type, config)
                    fallbacks.append(LLMProviderFactory.create(**fb_config))

            if fallbacks:
                self._provider = FallbackLLMProvider(primary=primary, fallbacks=fallbacks)
                logger.info("LLMClient initialized with fallback: %s -> %s",
                            self._provider_type, [f.provider_name for f in fallbacks])
                return

        self._provider = primary

    def _build_provider_config(self, provider_type: str, config: dict) -> Dict[str, Any]:
        """
        根据供应商类型构建Provider配置

        每个供应商的API Key、模型名称、API Base等配置项名称不同，
        此方法统一从Flask配置中提取对应参数。

        Args:
            provider_type: 供应商类型
            config: Flask配置字典

        Returns:
            Provider初始化参数字典
        """
        provider_type = provider_type.upper()
        api_key = config.get(f"{provider_type}_API_KEY", "")
        model_name = config.get(f"{provider_type}_MODEL_NAME", "")
        api_base = config.get(f"{provider_type}_API_BASE", "")

        default_models = {
            "DASHSCOPE": "qwen-plus",
            "OPENAI": "gpt-4",
            "CLAUDE": "claude-3-sonnet-20240229",
            "OLLAMA": "qwen2",
        }
        default_bases = {
            "OPENAI": "https://api.openai.com/v1",
            "CLAUDE": "https://api.anthropic.com",
            "OLLAMA": "http://localhost:11434",
        }

        if not model_name:
            model_name = default_models.get(provider_type, self._model_name)
        if not api_base:
            api_base = default_bases.get(provider_type, "")

        return {
            "provider_type": provider_type.lower(),
            "api_key": api_key,
            "model_name": model_name,
            "api_base": api_base,
        }

    def _ensure_configured(self) -> None:
        if self._configured:
            return
        self._try_configure_from_app()

    def configure(
        self,
        api_key: str = "",
        model_name: str = "qwen-plus",
        provider_type: str = "dashscope",
        **kwargs,
    ) -> None:
        """
        手动配置LLM客户端

        Args:
            api_key: API密钥
            model_name: 模型名称
            provider_type: 供应商类型(dashscope/openai/claude/ollama)
            **kwargs: 其他配置参数
        """
        self._api_key = api_key
        self._model_name = model_name
        self._provider_type = provider_type
        self._mock_mode = not bool(api_key) and provider_type not in ("ollama",)
        self._configured = True

        if not self._mock_mode:
            from app.core.llm_providers import LLMProviderFactory
            self._provider = LLMProviderFactory.create(
                provider_type=provider_type,
                api_key=api_key,
                model_name=model_name,
                **kwargs,
            )

        logger.info("LLMClient manually configured, provider: %s, model: %s, mock_mode: %s",
                     provider_type, model_name, self._mock_mode)

    def _get_circuit_breaker(self, provider_name: str):
        """获取或创建指定Provider的熔断器"""
        from app.core.circuit_breaker import CircuitBreaker
        if provider_name not in self._circuit_breakers:
            self._circuit_breakers[provider_name] = CircuitBreaker(
                failure_threshold=10, recovery_timeout=30.0
            )
        return self._circuit_breakers[provider_name]

    def _chat_with_retry(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Dict[str, Any]:
        """带重试和熔断的chat调用"""
        from app.core.llm_exceptions import is_retryable, LLMTimeoutError
        from app.core.circuit_breaker import CircuitBreakerOpenError

        cb = self._get_circuit_breaker(self._provider_type)

        last_error = None
        for attempt in range(self._max_retries):
            try:
                result = cb.call(
                    self._provider.chat,
                    messages, temperature, max_tokens, **kwargs
                )
                return result
            except CircuitBreakerOpenError:
                wait_time = cb.recovery_timeout - (time.time() - cb._last_failure_time)
                if wait_time > 0:
                    logger.warning(
                        "Circuit breaker open, waiting %.1fs for half_open transition",
                        wait_time,
                    )
                    cooperative_sleep(min(wait_time, self._retry_base_delay * 2))
                current_state = cb.state
                if current_state == "half_open":
                    try:
                        result = cb.call(
                            self._provider.chat,
                            messages, temperature, max_tokens, **kwargs
                        )
                        return result
                    except CircuitBreakerOpenError:
                        raise
                else:
                    raise
            except Exception as e:
                last_error = e
                if not is_retryable(e):
                    raise
                if attempt < self._max_retries - 1:
                    delay = exponential_backoff_with_jitter(attempt, self._retry_base_delay)
                    logger.warning(
                        "LLM chat retryable error (attempt %d/%d): %s, retrying in %.1fs",
                        attempt + 1, self._max_retries, str(e), delay
                    )
                    cooperative_sleep(delay)

        if last_error is not None:
            raise last_error
        raise RuntimeError("Unexpected retry loop exit")

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        user_id: str = "",
        request_id: str = "",
        **kwargs,
    ) -> Dict[str, Any]:
        self._ensure_configured()

        current_provider_id = id(self._provider) if self._provider else None
        if current_provider_id != self._last_provider_id:
            self._cache.clear()
            self._last_provider_id = current_provider_id

        cache_key = self._build_cache_key(messages, temperature)
        cached = self._cache.get(cache_key)
        if cached is not None:
            logger.debug("LLM cache hit")
            self._cache_hits += 1
            return cached

        self._cache_misses += 1

        if self._mock_mode:
            result = self._mock_response(messages)
            self._cache.put(cache_key, result)
            return result

        if self._concurrency_limiter and not self._concurrency_limiter.acquire(timeout=5.0):
            logger.warning("LLM concurrency limit reached, request rejected")
            raise RuntimeError("LLM concurrent call limit reached, please retry later")

        try:
            start = time.time()
            result = self._chat_with_retry(messages, temperature, max_tokens, **kwargs)
            duration = time.time() - start
            if result.get("content"):
                self._cache.put(cache_key, result)
            self._request_count += 1
            total_tokens = result.get("total_tokens", 0)
            self._total_tokens += total_tokens
            try:
                from app.core.metrics import record_llm_call
                record_llm_call(
                    model=self._model_name,
                    provider=self._provider_type,
                    duration=duration,
                    tokens=total_tokens,
                    status="success",
                )
            except Exception as e:
                logger.debug("Metrics recording failed: %s", str(e))
            self._log_audit(
                request_id=request_id, user_id=user_id,
                prompt=messages[-1].get("content", "") if messages else "",
                completion=result.get("content", ""),
                token_usage={"total": total_tokens},
                duration_ms=int(duration * 1000), status="success",
            )
            return result
        except Exception as e:
            logger.error("LLM chat error: %s", str(e))
            duration = time.time() - start if 'start' in dir() else 0
            try:
                from app.core.metrics import record_llm_call
                record_llm_call(
                    model=self._model_name,
                    provider=self._provider_type,
                    duration=0,
                    tokens=0,
                    status="error",
                )
            except Exception as e:
                logger.debug("Error metrics recording failed: %s", str(e))
            self._log_audit(
                request_id=request_id, user_id=user_id,
                prompt=messages[-1].get("content", "") if messages else "",
                completion="",
                token_usage={"total": 0},
                duration_ms=int(duration * 1000) if isinstance(duration, float) else 0,
                status="error", error_message=str(e),
            )
            raise
        finally:
            if self._concurrency_limiter:
                self._concurrency_limiter.release()

    def chat_stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        user_id: str = "",
        request_id: str = "",
        **kwargs,
    ) -> Generator[str, None, None]:
        self._ensure_configured()

        if self._mock_mode:
            yield from self._mock_stream(messages)
            return

        from app.core.llm_exceptions import LLMTimeoutError

        if self._concurrency_limiter and not self._concurrency_limiter.acquire(timeout=5.0):
            logger.warning("LLM concurrency limit reached, stream request rejected")
            raise RuntimeError("LLM concurrent call limit reached, please retry later")

        try:
            has_content = False
            start = time.time()
            first_token_received = False
            full_content = ""
            for chunk in self._provider.chat_stream(messages, temperature, max_tokens, **kwargs):
                if not first_token_received:
                    first_token_received = True
                    if time.time() - start > self._stream_first_token_timeout:
                        raise LLMTimeoutError(
                            f"First token timeout after {self._stream_first_token_timeout}s"
                        )
                has_content = True
                full_content += chunk
                yield chunk
            if not has_content:
                logger.warning("Provider stream returned no content, falling back to mock")
                yield from self._mock_stream(messages)
            self._request_count += 1
            duration = time.time() - start
            try:
                from app.core.metrics import record_llm_call
                record_llm_call(
                    model=self._model_name,
                    provider=self._provider_type,
                    duration=duration,
                    tokens=0,
                    status="success",
                )
            except Exception as e:
                logger.debug("Stream metrics recording failed: %s", str(e))
            self._log_audit(
                request_id=request_id, user_id=user_id,
                prompt=messages[-1].get("content", "") if messages else "",
                completion=full_content[:500],
                token_usage={"total": 0},
                duration_ms=int(duration * 1000), status="success",
            )
        except LLMTimeoutError:
            raise
        except Exception as e:
            logger.error("LLM stream error: %s, falling back to mock", str(e))
            duration = time.time() - start if 'start' in dir() else 0
            try:
                from app.core.metrics import record_llm_call
                record_llm_call(
                    model=self._model_name,
                    provider=self._provider_type,
                    duration=0,
                    tokens=0,
                    status="error",
                )
            except Exception as e:
                logger.debug("Stream error metrics recording failed: %s", str(e))
            self._log_audit(
                request_id=request_id, user_id=user_id,
                prompt=messages[-1].get("content", "") if messages else "",
                completion="",
                token_usage={"total": 0},
                duration_ms=int(duration * 1000) if isinstance(duration, float) else 0,
                status="error", error_message=str(e),
            )
            raise
        finally:
            if self._concurrency_limiter:
                self._concurrency_limiter.release()

    def _mock_response(self, messages: List[Dict]) -> Dict[str, Any]:
        last_message = messages[-1]["content"] if messages else ""
        mock_content = self._generate_mock_content(last_message)
        return {"content": mock_content, "total_tokens": len(mock_content)}

    def _mock_stream(self, messages: List[Dict]) -> Generator[str, None, None]:
        last_message = messages[-1]["content"] if messages else ""
        mock_content = self._generate_mock_content(last_message)

        chunk_size = 2
        for i in range(0, len(mock_content), chunk_size):
            yield mock_content[i : i + chunk_size]
            cooperative_sleep(0.03)

    def _generate_mock_content(self, query: str) -> str:
        real_query = self._extract_user_query(query)

        if any(kw in real_query for kw in ["天气", "气温", "温度"]):
            return (
                f"关于您查询的「{real_query}」：\n\n"
                "当前为模拟模式，无法获取实时天气数据。如需真实天气信息，请配置API_KEY和TAVILY_API_KEY。\n\n"
                "示例回复：今天天气晴朗，气温约25°C，适合户外活动。明天预计多云转晴，气温20-28°C。"
            )
        elif any(kw in real_query for kw in ["订单", "销售额", "客户", "业绩"]):
            return (
                f"关于您查询的「{real_query}」：\n\n"
                "当前为模拟模式，无法连接企业数据系统。如需真实数据，请配置API_KEY。\n\n"
                "示例回复：本月销售额为¥1,250,000，较上月增长12%。"
            )
        elif any(kw in real_query for kw in ["总结", "核心", "概要"]):
            return (
                f"关于您查询的「{real_query}」：\n\n"
                "根据文档内容分析，核心要点如下：\n\n"
                "1. 文档主要讨论了相关领域的核心概念和方法论\n"
                "2. 提出了若干关键技术和实施路径\n"
                "3. 对未来发展趋势进行了展望和预测\n\n"
                "（当前为模拟模式，请配置API_KEY获取基于真实文档的回答）"
            )
        elif any(kw in real_query for kw in ["你好", "嗨", "hi", "hello", "在吗"]):
            return "你好！我是智能文档助手，可以帮你查询文档内容、搜索实时信息、分析数据等。请问有什么可以帮你的？"
        else:
            return (
                f"收到您的问题：「{real_query}」\n\n"
                "这是一个模拟回复。当前系统未配置API_KEY，无法调用大语言模型。\n\n"
                "配置方法：在环境变量中设置对应供应商的API_KEY，然后重启服务即可。\n\n"
                "在真实模式下，我将基于知识库和实时信息为您提供准确、详细的回答。"
            )

    @staticmethod
    def _extract_user_query(text: str) -> str:
        if "用户问题：" in text:
            import re
            match = re.search(r"用户问题[：:]\s*(.+?)(?:\n|$)", text)
            if match:
                return match.group(1).strip()
        if len(text) > 100:
            return text[:50] + "..."
        return text

    @staticmethod
    def _build_cache_key(messages: List[Dict], temperature: float) -> str:
        from app.utils.helpers import generate_hash
        content = json.dumps(messages, ensure_ascii=False) + str(temperature)
        return f"llm:{generate_hash(content)}"

    def _log_audit(
        self,
        request_id: str,
        user_id: str,
        prompt: str,
        completion: str,
        token_usage: Dict[str, int],
        duration_ms: int,
        status: str = "success",
        error_message: Optional[str] = None,
    ) -> None:
        """记录LLM调用审计日志"""
        if self._audit_logger is None:
            return
        try:
            self._audit_logger.log_call(
                request_id=request_id or "unknown",
                user_id=user_id or "anonymous",
                provider=self._provider_type,
                model=self._model_name,
                prompt=prompt,
                completion=completion,
                token_usage=token_usage,
                duration_ms=duration_ms,
                status=status,
                error_message=error_message,
            )
        except Exception as e:
            logger.warning("Failed to log LLM audit: %s", str(e))

    def get_stats(self) -> Dict[str, Any]:
        total_lookups = self._cache_hits + self._cache_misses
        cache_hit_rate = round((self._cache_hits / total_lookups) * 100, 1) if total_lookups > 0 else 0.0
        stats = {
            "request_count": self._request_count,
            "total_tokens": self._total_tokens,
            "cache_size": self._cache.size(),
            "cache_hits": self._cache_hits,
            "cache_misses": self._cache_misses,
            "cache_hit_rate": cache_hit_rate,
            "mock_mode": self._mock_mode,
            "provider_type": self._provider_type,
            "model_name": self._model_name,
        }
        if self._provider:
            stats["provider_stats"] = self._provider.get_stats()
        if self._concurrency_limiter:
            stats["concurrency"] = self._concurrency_limiter.stats
        return stats

    def health_check(self) -> Dict[str, Any]:
        """
        健康检查 - 检查Provider可用性和熔断器状态

        Returns:
            {
                "primary": {"healthy": bool, "provider": str, "model": str, ...},
                "circuit_breakers": {"dashscope": {"state": str, ...}, ...}
            }
        """
        result: Dict[str, Any] = {"primary": {}, "circuit_breakers": {}}

        if self._provider:
            try:
                info = self._provider.get_model_info()
                result["primary"] = {
                    "healthy": True,
                    "provider": info.get("provider", self._provider_type),
                    "model": info.get("model", self._model_name),
                }
            except Exception:
                result["primary"] = {
                    "healthy": False,
                    "provider": self._provider_type,
                    "model": self._model_name,
                    "error": "Provider health check failed",
                }
        else:
            result["primary"] = {
                "healthy": False,
                "provider": self._provider_type,
                "model": self._model_name,
                "error": "No provider configured",
            }

        for name, cb in self._circuit_breakers.items():
            result["circuit_breakers"][name] = {
                "state": cb.state,
                "failure_threshold": cb.failure_threshold,
                "recovery_timeout": cb.recovery_timeout,
            }

        return result
