"""
LLM Provider抽象层 - 统一多模型供应商调用接口

架构设计：
    BaseLLMProvider (抽象基类)
        ├── DashScopeProvider   - 阿里云通义千问系列
        ├── OpenAIProvider      - OpenAI GPT系列
        ├── ClaudeProvider      - Anthropic Claude系列
        └── OllamaProvider      - 本地模型(Ollama)

    LLMProviderFactory (工厂类)
        - 根据配置创建对应的Provider实例
        - 支持运行时动态切换Provider
        - 内置降级策略：主Provider失败时自动切换到备用Provider

使用方式：
    provider = LLMProviderFactory.create("openai", api_key="...", model="gpt-4")
    result = provider.chat(messages=[{"role": "user", "content": "你好"}])
    for chunk in provider.chat_stream(messages=[...]):
        print(chunk, end="")
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, Generator, List, Optional

from app.utils.logger import logger


class BaseLLMProvider(ABC):
    """
    LLM供应商抽象基类 - 定义统一的模型调用接口

    所有LLM供应商实现必须继承此基类并实现以下方法：
    - chat: 同步对话接口
    - chat_stream: 流式对话接口
    - get_model_info: 获取模型信息

    子类还应实现：
    - _validate_config: 验证配置有效性
    - _handle_error: 统一错误处理
    """

    def __init__(
        self,
        api_key: str = "",
        model_name: str = "",
        api_base: str = "",
        **kwargs,
    ):
        self._api_key = api_key
        self._model_name = model_name
        self._api_base = api_base
        self._extra_config = kwargs
        self._request_count = 0
        self._total_tokens = 0
        self._last_error = None

    @property
    def provider_name(self) -> str:
        return self.__class__.__name__

    @property
    def model_name(self) -> str:
        return self._model_name

    @abstractmethod
    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        同步对话接口

        Args:
            messages: 对话消息列表，格式 [{"role": "user/assistant/system", "content": "..."}]
            temperature: 生成温度，0-1之间，越高越随机
            max_tokens: 最大生成Token数

        Returns:
            统一格式: {"content": str, "total_tokens": int, "error": Optional[str]}
        """

    @abstractmethod
    def chat_stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Generator[str, None, None]:
        """
        流式对话接口

        Args:
            messages: 对话消息列表
            temperature: 生成温度
            max_tokens: 最大生成Token数

        Yields:
            逐个生成的文本片段
        """

    @abstractmethod
    def get_model_info(self) -> Dict[str, Any]:
        """
        获取当前模型信息

        Returns:
            {"provider": str, "model": str, "max_context": int, "supports_streaming": bool}
        """

    def get_stats(self) -> Dict[str, Any]:
        return {
            "provider": self.provider_name,
            "model": self._model_name,
            "request_count": self._request_count,
            "total_tokens": self._total_tokens,
            "last_error": self._last_error,
        }

    def _build_response(self, content: str, total_tokens: int = 0, error: str = "") -> Dict[str, Any]:
        return {
            "content": content,
            "total_tokens": total_tokens,
            "error": error if error else None,
        }


class DashScopeProvider(BaseLLMProvider):
    """
    阿里云DashScope供应商 - 支持通义千问系列模型

    支持模型：qwen-plus, qwen-max, qwen-turbo, qwen-long等
    API文档：https://help.aliyun.com/document_detail/2712195.html
    """

    def __init__(self, api_key: str = "", model_name: str = "qwen-plus", **kwargs):
        super().__init__(api_key=api_key, model_name=model_name, **kwargs)

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Dict[str, Any]:
        try:
            import dashscope
            dashscope.api_key = self._api_key

            response = dashscope.Generation.call(
                model=self._model_name,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                result_format="message",
                stream=False,
            )

            if response.status_code == 200:
                content = response.output.choices[0].message.content
                usage = response.usage
                total_tokens = usage.total_tokens if usage else 0
                self._request_count += 1
                self._total_tokens += total_tokens
                return self._build_response(content or "", total_tokens)
            else:
                self._last_error = response.message
                logger.error("DashScope API error: %s", response.message)
                return self._build_response("", 0, response.message)

        except ImportError:
            return self._build_response("", 0, "DashScope SDK未安装，请执行: pip install dashscope")
        except Exception as e:
            self._last_error = str(e)
            logger.error("DashScope chat error: %s", str(e))
            return self._build_response("", 0, str(e))

    def chat_stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Generator[str, None, None]:
        try:
            import dashscope
            dashscope.api_key = self._api_key

            responses = dashscope.Generation.call(
                model=self._model_name,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                result_format="message",
                stream=True,
            )

            previous_content = ""
            for response in responses:
                if response.status_code == 200:
                    content = response.output.choices[0].message.content or ""
                    if content and len(content) > len(previous_content):
                        delta = content[len(previous_content):]
                        previous_content = content
                        yield delta
                    usage = getattr(response, "usage", None)
                    if usage:
                        self._total_tokens += usage.total_tokens
                else:
                    self._last_error = response.message
                    logger.error("DashScope stream error: %s", response.message)
                    break

            self._request_count += 1

        except ImportError:
            logger.warning("DashScope SDK not installed, yielding mock stream")
            yield "[DashScope SDK未安装]"
        except Exception as e:
            self._last_error = str(e)
            logger.error("DashScope stream error: %s", str(e))
            yield f"[调用失败: {str(e)}]"

    def get_model_info(self) -> Dict[str, Any]:
        model_context_map = {
            "qwen-plus": 131072,
            "qwen-max": 32768,
            "qwen-turbo": 131072,
            "qwen-long": 10000000,
        }
        return {
            "provider": "dashscope",
            "model": self._model_name,
            "max_context": model_context_map.get(self._model_name, 8192),
            "supports_streaming": True,
        }


class OpenAIProvider(BaseLLMProvider):
    """
    OpenAI供应商 - 支持GPT系列模型

    支持模型：gpt-4, gpt-4-turbo, gpt-3.5-turbo等
    兼容所有OpenAI API兼容的端点（如Azure OpenAI、各种代理服务）
    """

    def __init__(
        self,
        api_key: str = "",
        model_name: str = "gpt-4",
        api_base: str = "https://api.openai.com/v1",
        **kwargs,
    ):
        super().__init__(api_key=api_key, model_name=model_name, api_base=api_base, **kwargs)

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Dict[str, Any]:
        try:
            import openai

            client = openai.OpenAI(api_key=self._api_key, base_url=self._api_base)
            response = client.chat.completions.create(
                model=self._model_name,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )

            content = response.choices[0].message.content or ""
            total_tokens = response.usage.total_tokens if response.usage else 0
            self._request_count += 1
            self._total_tokens += total_tokens
            return self._build_response(content, total_tokens)

        except ImportError:
            return self._build_response("", 0, "OpenAI SDK未安装，请执行: pip install openai")
        except Exception as e:
            self._last_error = str(e)
            logger.error("OpenAI chat error: %s", str(e))
            return self._build_response("", 0, str(e))

    def chat_stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Generator[str, None, None]:
        try:
            import openai

            client = openai.OpenAI(api_key=self._api_key, base_url=self._api_base)
            stream = client.chat.completions.create(
                model=self._model_name,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
            )

            for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content

            self._request_count += 1

        except ImportError:
            logger.warning("OpenAI SDK not installed, yielding mock stream")
            yield "[OpenAI SDK未安装]"
        except Exception as e:
            self._last_error = str(e)
            logger.error("OpenAI stream error: %s", str(e))
            yield f"[调用失败: {str(e)}]"

    def get_model_info(self) -> Dict[str, Any]:
        model_context_map = {
            "gpt-4": 8192,
            "gpt-4-turbo": 128000,
            "gpt-4o": 128000,
            "gpt-4o-mini": 128000,
            "gpt-3.5-turbo": 16385,
        }
        return {
            "provider": "openai",
            "model": self._model_name,
            "max_context": model_context_map.get(self._model_name, 8192),
            "supports_streaming": True,
        }


class ClaudeProvider(BaseLLMProvider):
    """
    Anthropic Claude供应商 - 支持Claude系列模型

    支持模型：claude-3-opus, claude-3-sonnet, claude-3-haiku等
    API文档：https://docs.anthropic.com/claude/reference
    """

    def __init__(
        self,
        api_key: str = "",
        model_name: str = "claude-3-sonnet-20240229",
        api_base: str = "https://api.anthropic.com",
        **kwargs,
    ):
        super().__init__(api_key=api_key, model_name=model_name, api_base=api_base, **kwargs)

    def _convert_messages(self, messages: List[Dict[str, str]]) -> tuple:
        """
        将OpenAI格式消息转换为Claude格式

        Claude API要求system消息单独传递，messages中不包含system角色。
        同时将messages列表拆分为system_prompt和对话消息列表。

        Args:
            messages: OpenAI格式的消息列表

        Returns:
            (system_prompt, converted_messages) 元组
        """
        system_prompt = ""
        converted = []
        for msg in messages:
            if msg["role"] == "system":
                system_prompt += msg["content"] + "\n"
            else:
                converted.append({"role": msg["role"], "content": msg["content"]})
        return system_prompt.strip(), converted

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Dict[str, Any]:
        try:
            import anthropic

            client = anthropic.Anthropic(api_key=self._api_key)
            system_prompt, converted_messages = self._convert_messages(messages)

            params = {
                "model": self._model_name,
                "messages": converted_messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
            if system_prompt:
                params["system"] = system_prompt

            response = client.messages.create(**params)

            content = response.content[0].text if response.content else ""
            input_tokens = response.usage.input_tokens if response.usage else 0
            output_tokens = response.usage.output_tokens if response.usage else 0
            total_tokens = input_tokens + output_tokens
            self._request_count += 1
            self._total_tokens += total_tokens
            return self._build_response(content, total_tokens)

        except ImportError:
            return self._build_response("", 0, "Anthropic SDK未安装，请执行: pip install anthropic")
        except Exception as e:
            self._last_error = str(e)
            logger.error("Claude chat error: %s", str(e))
            return self._build_response("", 0, str(e))

    def chat_stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Generator[str, None, None]:
        try:
            import anthropic

            client = anthropic.Anthropic(api_key=self._api_key)
            system_prompt, converted_messages = self._convert_messages(messages)

            params = {
                "model": self._model_name,
                "messages": converted_messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
            if system_prompt:
                params["system"] = system_prompt

            with client.messages.stream(**params) as stream:
                for text in stream.text_stream:
                    yield text

            self._request_count += 1

        except ImportError:
            logger.warning("Anthropic SDK not installed, yielding mock stream")
            yield "[Anthropic SDK未安装]"
        except Exception as e:
            self._last_error = str(e)
            logger.error("Claude stream error: %s", str(e))
            yield f"[调用失败: {str(e)}]"

    def get_model_info(self) -> Dict[str, Any]:
        model_context_map = {
            "claude-3-opus-20240229": 200000,
            "claude-3-sonnet-20240229": 200000,
            "claude-3-haiku-20240307": 200000,
            "claude-3-5-sonnet-20241022": 200000,
        }
        return {
            "provider": "claude",
            "model": self._model_name,
            "max_context": model_context_map.get(self._model_name, 200000),
            "supports_streaming": True,
        }


class OllamaProvider(BaseLLMProvider):
    """
    Ollama本地模型供应商 - 支持通过Ollama运行的本地模型

    支持模型：llama3, mistral, qwen2, glm4等（取决于本地Ollama安装的模型）
    API文档：https://github.com/ollama/ollama/blob/main/docs/api.md

    优势：数据不出本机，适合隐私敏感场景
    劣势：依赖本地GPU/CPU资源，推理速度受硬件限制
    """

    def __init__(
        self,
        api_key: str = "",
        model_name: str = "qwen2",
        api_base: str = "http://localhost:11434",
        **kwargs,
    ):
        super().__init__(api_key=api_key, model_name=model_name, api_base=api_base, **kwargs)

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Dict[str, Any]:
        try:
            import requests

            response = requests.post(
                f"{self._api_base}/api/chat",
                json={
                    "model": self._model_name,
                    "messages": messages,
                    "stream": False,
                    "options": {
                        "temperature": temperature,
                        "num_predict": max_tokens,
                    },
                },
                timeout=120,
            )
            response.raise_for_status()

            data = response.json()
            content = data.get("message", {}).get("content", "")
            eval_count = data.get("eval_count", 0)
            prompt_eval_count = data.get("prompt_eval_count", 0)
            total_tokens = eval_count + prompt_eval_count
            self._request_count += 1
            self._total_tokens += total_tokens
            return self._build_response(content, total_tokens)

        except ImportError:
            return self._build_response("", 0, "requests库未安装")
        except Exception as e:
            self._last_error = str(e)
            logger.error("Ollama chat error: %s", str(e))
            return self._build_response("", 0, str(e))

    def chat_stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Generator[str, None, None]:
        try:
            import requests

            response = requests.post(
                f"{self._api_base}/api/chat",
                json={
                    "model": self._model_name,
                    "messages": messages,
                    "stream": True,
                    "options": {
                        "temperature": temperature,
                        "num_predict": max_tokens,
                    },
                },
                stream=True,
                timeout=120,
            )
            response.raise_for_status()

            for line in response.iter_lines():
                if line:
                    import json
                    data = json.loads(line)
                    content = data.get("message", {}).get("content", "")
                    if content:
                        yield content

            self._request_count += 1

        except ImportError:
            logger.warning("requests library not installed, yielding mock stream")
            yield "[requests库未安装]"
        except Exception as e:
            self._last_error = str(e)
            logger.error("Ollama stream error: %s", str(e))
            yield f"[调用失败: {str(e)}]"

    def get_model_info(self) -> Dict[str, Any]:
        return {
            "provider": "ollama",
            "model": self._model_name,
            "max_context": 8192,
            "supports_streaming": True,
        }


class LLMProviderFactory:
    """
    LLM供应商工厂 - 根据配置创建对应的Provider实例

    支持的供应商类型：
    - dashscope: 阿里云通义千问
    - openai: OpenAI GPT系列
    - claude: Anthropic Claude系列
    - ollama: 本地Ollama模型

    降级策略：
    当主Provider调用失败时，自动尝试备用Provider。
    通过配置fallback_providers指定降级顺序。
    """

    _registry: Dict[str, type] = {
        "dashscope": DashScopeProvider,
        "openai": OpenAIProvider,
        "claude": ClaudeProvider,
        "ollama": OllamaProvider,
    }

    @classmethod
    def create(
        cls,
        provider_type: str,
        api_key: str = "",
        model_name: str = "",
        api_base: str = "",
        **kwargs,
    ) -> BaseLLMProvider:
        """
        创建LLM供应商实例

        Args:
            provider_type: 供应商类型(dashscope/openai/claude/ollama)
            api_key: API密钥
            model_name: 模型名称
            api_base: API基础URL（可选，用于自定义端点）
            **kwargs: 其他供应商特定配置

        Returns:
            BaseLLMProvider实例

        Raises:
            ValueError: 不支持的供应商类型
        """
        provider_type = provider_type.lower()
        if provider_type not in cls._registry:
            supported = ", ".join(cls._registry.keys())
            raise ValueError(
                f"不支持的LLM供应商类型: {provider_type}，支持的类型: {supported}"
            )

        provider_class = cls._registry[provider_type]
        return provider_class(
            api_key=api_key,
            model_name=model_name,
            api_base=api_base,
            **kwargs,
        )

    @classmethod
    def register(cls, provider_type: str, provider_class: type) -> None:
        """
        注册自定义LLM供应商

        扩展点：第三方开发者可以通过此方法注册自定义Provider，
        无需修改框架核心代码。

        Args:
            provider_type: 供应商类型标识
            provider_class: 供应商类（必须继承BaseLLMProvider）
        """
        if not issubclass(provider_class, BaseLLMProvider):
            raise TypeError(f"{provider_class} 必须继承 BaseLLMProvider")
        cls._registry[provider_type.lower()] = provider_class
        logger.info("Registered LLM provider: %s", provider_type)

    @classmethod
    def list_providers(cls) -> List[str]:
        return list(cls._registry.keys())

    @classmethod
    def create_with_fallback(
        cls,
        primary_config: Dict[str, Any],
        fallback_configs: Optional[List[Dict[str, Any]]] = None,
    ) -> "FallbackLLMProvider":
        """
        创建带降级策略的LLM供应商

        当主Provider调用失败时，按顺序尝试备用Provider，
        确保服务高可用。

        Args:
            primary_config: 主Provider配置 {"provider_type": str, "api_key": str, ...}
            fallback_configs: 备用Provider配置列表

        Returns:
            FallbackLLMProvider实例
        """
        primary = cls.create(**primary_config)
        fallbacks = []
        if fallback_configs:
            for config in fallback_configs:
                fallbacks.append(cls.create(**config))
        return FallbackLLMProvider(primary=primary, fallbacks=fallbacks)


class FallbackLLMProvider(BaseLLMProvider):
    """
    降级LLM供应商 - 主Provider失败时自动切换到备用Provider

    降级策略：
    1. 优先使用主Provider
    2. 主Provider返回错误时，依次尝试备用Provider
    3. 所有Provider都失败时，返回最后一个错误信息
    4. 流式调用失败时，切换到下一个Provider重新开始流式输出

    适用场景：
    - 主模型+备用模型的高可用部署
    - 不同规格模型的成本优化（主用便宜模型，备用高性能模型）
    - 跨云厂商容灾
    """

    def __init__(
        self,
        primary: BaseLLMProvider,
        fallbacks: Optional[List[BaseLLMProvider]] = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._primary = primary
        self._fallbacks = fallbacks or []
        self._all_providers = [primary] + self._fallbacks

    @property
    def provider_name(self) -> str:
        return f"FallbackProvider(primary={self._primary.provider_name})"

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Dict[str, Any]:
        last_error = ""
        for provider in self._all_providers:
            try:
                result = provider.chat(messages, temperature, max_tokens, **kwargs)
                if not result.get("error"):
                    self._request_count += 1
                    self._total_tokens += result.get("total_tokens", 0)
                    return result
                last_error = result["error"]
                logger.warning(
                    "Provider %s failed, trying next: %s",
                    provider.provider_name, last_error,
                )
            except Exception as e:
                last_error = str(e)
                logger.warning(
                    "Provider %s exception, trying next: %s",
                    provider.provider_name, last_error,
                )

        return self._build_response("", 0, f"所有Provider均失败，最后错误: {last_error}")

    def chat_stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        **kwargs,
    ) -> Generator[str, None, None]:
        for provider in self._all_providers:
            try:
                has_content = False
                for chunk in provider.chat_stream(messages, temperature, max_tokens, **kwargs):
                    has_content = True
                    yield chunk
                if has_content:
                    self._request_count += 1
                    return
            except Exception as e:
                logger.warning(
                    "Provider %s stream failed, trying next: %s",
                    provider.provider_name, str(e),
                )

        yield "[所有Provider均失败，无法生成回复]"

    def get_model_info(self) -> Dict[str, Any]:
        return self._primary.get_model_info()

    def get_stats(self) -> Dict[str, Any]:
        stats = super().get_stats()
        stats["providers"] = [p.get_stats() for p in self._all_providers]
        return stats
