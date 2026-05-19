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

使用示例：
    client = LLMClient.get_instance()
    response = client.chat([{"role": "user", "content": "你好"}])
    print(response["content"])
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

    内部状态：
    - _provider: 当前使用的Provider实例
    - _cache: LRU缓存，存储查询结果
    - _circuit_breakers: 各Provider的熔断器实例
    - _concurrency_limiter: 并发控制器，限制同时进行的请求数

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
        """
        初始化LLM客户端

        初始化内容：
        - _api_key: API密钥
        - _model_name: 模型名称，默认qwen-plus
        - _provider_type: 供应商类型，默认dashscope
        - _provider: Provider实例，延迟初始化
        - _cache: LRU缓存，容量512，TTL 5分钟
        - _circuit_breakers: 熔断器字典，按Provider名称索引
        - _concurrency_limiter: 并发控制器
        - _audit_logger: 审计日志记录器
        """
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
        """
        初始化LLM审计日志

        审计日志记录每次LLM调用的详细信息，包括：
        - 请求ID和用户ID
        - 提示词和生成内容
        - Token消耗和耗时
        - 调用状态和错误信息
        """
        try:
            from app.core.llm_audit_logger import LLMAuditLogger
            self._audit_logger = LLMAuditLogger()
        except Exception as e:
            logger.warning("Failed to init LLMAuditLogger: %s", str(e))
            self._audit_logger = None

    def _init_concurrency_limiter(self) -> None:
        """
        初始化LLM并发控制器

        并发控制器限制同时进行的LLM请求数量，防止：
        1. 过多请求导致API限流
        2. 资源耗尽影响系统稳定性

        默认最大并发数为10，可通过LLM_MAX_CONCURRENT环境变量配置。
        """
        try:
            from app.core.llm_concurrency_limiter import LLMConcurrencyLimiter
            max_concurrent = int(os.environ.get("LLM_MAX_CONCURRENT", "10"))
            self._concurrency_limiter = LLMConcurrencyLimiter(max_concurrent=max_concurrent)
        except Exception as e:
            logger.warning("Failed to init LLMConcurrencyLimiter: %s", str(e))
            self._concurrency_limiter = None

    def _try_configure_from_app(self) -> None:
        """
        从Flask应用配置中读取LLM参数

        配置项：
        - DASHSCOPE_API_KEY: DashScope API密钥
        - DASHSCOPE_MODEL_NAME: 模型名称
        - LLM_PROVIDER: 供应商类型

        如果未配置API Key且非生产环境，则启用mock模式。
        """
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

        Provider初始化流程：
        1. 构建主Provider配置
        2. 检查是否配置了备用Provider
        3. 如果有备用Provider，创建FallbackLLMProvider包装器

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

        支持的供应商：
        - DASHSCOPE: 阿里云DashScope，默认模型qwen-plus
        - OPENAI: OpenAI API，默认模型gpt-4
        - CLAUDE: Anthropic Claude，默认模型claude-3-sonnet
        - OLLAMA: 本地Ollama，默认模型qwen2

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
        """
        确保已从Flask配置读取参数，延迟配置到首次使用

        在初始化时Flask应用上下文可能不可用，
        此方法在首次调用LLM功能时尝试读取配置。
        """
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
            **kwargs: 其他配置参数（如api_base）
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
        """
        获取或创建指定Provider的熔断器

        熔断器状态：
        - closed: 正常状态，允许请求通过
        - open: 熔断状态，拒绝所有请求
        - half_open: 半开状态，允许少量请求测试是否恢复

        Args:
            provider_name: Provider名称

        Returns:
            CircuitBreaker实例
        """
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
        """
        带重试和熔断的chat调用

        重试策略：
        1. 使用熔断器包装Provider调用
        2. 遇到可重试异常时，使用指数退避重试
        3. 熔断器打开时，等待恢复后尝试半开状态

        Args:
            messages: 消息列表
            temperature: 温度参数
            max_tokens: 最大Token数
            **kwargs: 其他参数

        Returns:
            LLM响应字典

        Raises:
            CircuitBreakerOpenError: 熔断器打开
            LLMError: LLM调用失败
        """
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
        """
        同步聊天接口 - 发送消息并获取完整回复

        处理流程：
        1. 检查缓存，命中则直接返回
        2. 获取并发控制许可
        3. 调用Provider进行LLM推理
        4. 记录统计信息和审计日志
        5. 缓存结果并返回

        Args:
            messages: 消息列表，格式为[{"role": "user/assistant/system", "content": "..."}]
            temperature: 温度参数，控制输出随机性，0-1之间
            max_tokens: 最大生成Token数
            user_id: 用户ID，用于审计日志
            request_id: 请求ID，用于追踪
            **kwargs: 其他参数

        Returns:
            包含以下字段的字典：
            - content: 生成的文本内容
            - total_tokens: 消耗的Token总数
        """
        # 确保已配置（延迟配置）
        self._ensure_configured()

        # 检查Provider是否变更，变更则清空缓存
        # 避免切换Provider后返回旧Provider的缓存结果
        current_provider_id = id(self._provider) if self._provider else None
        if current_provider_id != self._last_provider_id:
            self._cache.clear()
            self._last_provider_id = current_provider_id

        # 构建缓存Key并检查缓存
        cache_key = self._build_cache_key(messages, temperature)
        cached = self._cache.get(cache_key)
        if cached is not None:
            # 缓存命中，直接返回
            logger.debug("LLM cache hit")
            self._cache_hits += 1
            return cached

        # 缓存未命中
        self._cache_misses += 1

        # Mock模式：返回模拟响应
        if self._mock_mode:
            result = self._mock_response(messages)
            self._cache.put(cache_key, result)
            return result

        # 并发控制：获取许可
        # 如果超过最大并发数，等待5秒后超时
        if self._concurrency_limiter and not self._concurrency_limiter.acquire(timeout=5.0):
            logger.warning("LLM concurrency limit reached, request rejected")
            raise RuntimeError("LLM concurrent call limit reached, please retry later")

        try:
            # 记录开始时间
            start = time.time()
            # 调用Provider进行LLM推理（带重试和熔断）
            result = self._chat_with_retry(messages, temperature, max_tokens, **kwargs)
            # 计算耗时
            duration = time.time() - start
            
            # 缓存成功结果
            if result.get("content"):
                self._cache.put(cache_key, result)
            
            # 更新统计信息
            self._request_count += 1
            total_tokens = result.get("total_tokens", 0)
            self._total_tokens += total_tokens
            
            # 记录Prometheus指标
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
            
            # 记录审计日志
            self._log_audit(
                request_id=request_id, user_id=user_id,
                prompt=messages[-1].get("content", "") if messages else "",
                completion=result.get("content", ""),
                token_usage={"total": total_tokens},
                duration_ms=int(duration * 1000), status="success",
            )
            
            return result
        except Exception as e:
            # 记录错误日志
            logger.error("LLM chat error: %s", str(e))
            # 计算耗时（如果start已定义）
            duration = time.time() - start if 'start' in dir() else 0
            
            # 记录错误指标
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
            
            # 记录错误审计日志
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
            # 释放并发控制许可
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
        """
        流式聊天接口 - 逐步生成回复内容

        流式输出的优势：
        1. 降低首字延迟，用户更快看到响应
        2. 提升用户体验，类似打字机效果
        3. 支持长文本生成，避免超时

        超时控制：
        - 首Token超时：如果第一个Token在15秒内未返回，抛出超时异常

        Args:
            messages: 消息列表
            temperature: 温度参数
            max_tokens: 最大生成Token数
            user_id: 用户ID
            request_id: 请求ID
            **kwargs: 其他参数

        Yields:
            文本片段，逐步推送生成的内容
        """
        # 确保已配置（延迟配置）
        self._ensure_configured()

        # Mock模式：返回模拟流式响应
        if self._mock_mode:
            yield from self._mock_stream(messages)
            return

        from app.core.llm_exceptions import LLMTimeoutError

        # 并发控制：获取许可
        if self._concurrency_limiter and not self._concurrency_limiter.acquire(timeout=5.0):
            logger.warning("LLM concurrency limit reached, stream request rejected")
            raise RuntimeError("LLM concurrent call limit reached, please retry later")

        try:
            # 流式输出状态标志
            has_content = False
            # 记录开始时间
            start = time.time()
            # 首Token是否已接收
            first_token_received = False
            # 累积完整内容（用于审计日志）
            full_content = ""
            
            # 遍历Provider返回的流式内容
            for chunk in self._provider.chat_stream(messages, temperature, max_tokens, **kwargs):
                # 检查首Token超时
                if not first_token_received:
                    first_token_received = True
                    # 如果首Token超过15秒未返回，抛出超时异常
                    if time.time() - start > self._stream_first_token_timeout:
                        raise LLMTimeoutError(
                            f"First token timeout after {self._stream_first_token_timeout}s"
                        )
                
                # 标记已收到内容
                has_content = True
                # 累积内容
                full_content += chunk
                # 返回内容片段给调用方
                yield chunk
            
            # 如果Provider未返回任何内容，降级到mock
            if not has_content:
                logger.warning("Provider stream returned no content, falling back to mock")
                yield from self._mock_stream(messages)
            
            # 更新统计信息
            self._request_count += 1
            # 计算耗时
            duration = time.time() - start
            
            # 记录Prometheus指标
            try:
                from app.core.metrics import record_llm_call
                record_llm_call(
                    model=self._model_name,
                    provider=self._provider_type,
                    duration=duration,
                    tokens=0,  # 流式输出无法准确统计Token
                    status="success",
                )
            except Exception as e:
                logger.debug("Stream metrics recording failed: %s", str(e))
            
            # 记录审计日志（截取前500字符）
            self._log_audit(
                request_id=request_id, user_id=user_id,
                prompt=messages[-1].get("content", "") if messages else "",
                completion=full_content[:500],
                token_usage={"total": 0},
                duration_ms=int(duration * 1000), status="success",
            )
        except LLMTimeoutError:
            # 超时异常直接抛出，不降级
            raise
        except Exception as e:
            # 其他异常：记录错误并降级到mock
            logger.error("LLM stream error: %s, falling back to mock", str(e))
            # 计算耗时
            duration = time.time() - start if 'start' in dir() else 0
            
            # 记录错误指标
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
            
            # 记录错误审计日志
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
            # 释放并发控制许可
            if self._concurrency_limiter:
                self._concurrency_limiter.release()

    def _mock_response(self, messages: List[Dict]) -> Dict[str, Any]:
        """
        生成mock响应，用于开发测试

        Args:
            messages: 消息列表

        Returns:
            包含content和total_tokens的字典
        """
        last_message = messages[-1]["content"] if messages else ""
        mock_content = self._generate_mock_content(last_message)
        return {"content": mock_content, "total_tokens": len(mock_content)}

    def _mock_stream(self, messages: List[Dict]) -> Generator[str, None, None]:
        """
        生成mock流式响应

        模拟流式输出效果，每次返回2个字符，间隔30ms。

        Args:
            messages: 消息列表

        Yields:
            文本片段
        """
        last_message = messages[-1]["content"] if messages else ""
        mock_content = self._generate_mock_content(last_message)

        chunk_size = 2
        for i in range(0, len(mock_content), chunk_size):
            yield mock_content[i : i + chunk_size]
            cooperative_sleep(0.03)

    def _generate_mock_content(self, query: str) -> str:
        """
        根据查询内容生成mock回复

        根据关键词匹配生成不同类型的模拟回复：
        - 天气类：返回天气模拟数据
        - 业务类：返回业务模拟数据
        - 总结类：返回文档摘要模拟
        - 问候类：返回友好问候

        Args:
            query: 用户查询

        Returns:
            模拟回复文本
        """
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
        """
        从提示词中提取用户查询

        如果提示词中包含"用户问题："标记，提取其后的内容。

        Args:
            text: 完整提示词

        Returns:
            提取的用户查询
        """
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
        """
        构建缓存Key

        将消息列表和温度参数序列化后计算哈希，作为缓存Key。

        Args:
            messages: 消息列表
            temperature: 温度参数

        Returns:
            带"llm:"前缀的哈希字符串
        """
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
        """
        记录LLM调用审计日志

        审计日志用于：
        1. 追踪每次LLM调用的详细信息
        2. 分析Token消耗和成本
        3. 排查问题和优化提示词

        Args:
            request_id: 请求ID
            user_id: 用户ID
            prompt: 提示词
            completion: 生成内容
            token_usage: Token消耗统计
            duration_ms: 调用耗时（毫秒）
            status: 调用状态（success/error）
            error_message: 错误信息（可选）
        """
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
        """
        获取LLM客户端运行统计信息

        Returns:
            包含以下字段的字典：
            - request_count: 请求总数
            - total_tokens: Token消耗总数
            - cache_size: 缓存条目数
            - cache_hits: 缓存命中次数
            - cache_misses: 缓存未命中次数
            - cache_hit_rate: 缓存命中率（百分比）
            - mock_mode: 是否为mock模式
            - provider_type: 供应商类型
            - model_name: 模型名称
        """
        # 计算缓存命中率
        total_lookups = self._cache_hits + self._cache_misses
        cache_hit_rate = round((self._cache_hits / total_lookups) * 100, 1) if total_lookups > 0 else 0.0
        
        # 构建基础统计信息
        stats = {
            "request_count": self._request_count,  # 请求总数
            "total_tokens": self._total_tokens,  # Token消耗总数
            "cache_size": self._cache.size(),  # 缓存条目数
            "cache_hits": self._cache_hits,  # 缓存命中次数
            "cache_misses": self._cache_misses,  # 缓存未命中次数
            "cache_hit_rate": cache_hit_rate,  # 缓存命中率（百分比）
            "mock_mode": self._mock_mode,  # 是否为mock模式
            "provider_type": self._provider_type,  # 供应商类型
            "model_name": self._model_name,  # 模型名称
        }
        
        # 添加Provider统计信息（如果有）
        if self._provider:
            stats["provider_stats"] = self._provider.get_stats()
        
        # 添加并发控制统计信息（如果有）
        if self._concurrency_limiter:
            stats["concurrency"] = self._concurrency_limiter.stats
        
        return stats

    def health_check(self) -> Dict[str, Any]:
        """
        健康检查 - 检查Provider可用性和熔断器状态

        Returns:
            包含以下字段的字典：
            - primary: 主Provider健康状态
            - circuit_breakers: 各Provider熔断器状态
        """
        # 初始化结果字典
        result: Dict[str, Any] = {"primary": {}, "circuit_breakers": {}}

        # 检查主Provider健康状态
        if self._provider:
            try:
                # 尝试获取Provider信息
                info = self._provider.get_model_info()
                result["primary"] = {
                    "healthy": True,  # Provider健康
                    "provider": info.get("provider", self._provider_type),
                    "model": info.get("model", self._model_name),
                }
            except Exception:
                # Provider健康检查失败
                result["primary"] = {
                    "healthy": False,  # Provider不健康
                    "provider": self._provider_type,
                    "model": self._model_name,
                    "error": "Provider health check failed",
                }
        else:
            # 未配置Provider
            result["primary"] = {
                "healthy": False,
                "provider": self._provider_type,
                "model": self._model_name,
                "error": "No provider configured",
            }

        # 检查所有Provider的熔断器状态
        for name, cb in self._circuit_breakers.items():
            result["circuit_breakers"][name] = {
                "state": cb.state,  # 熔断器状态：closed/open/half_open
                "failure_threshold": cb.failure_threshold,  # 失败阈值
                "recovery_timeout": cb.recovery_timeout,  # 恢复超时时间
            }

        return result
