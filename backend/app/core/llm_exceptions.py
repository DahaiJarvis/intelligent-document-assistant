"""
LLM专用异常层次结构

异常分类：
    - 可重试异常：Timeout、RateLimit、ServerError
    - 不可重试异常：AuthError、ValidationError

使用方式：
    from app.core.llm_exceptions import LLMTimeoutError, is_retryable
    if is_retryable(error):
        retry()
"""


class LLMError(Exception):
    """LLM异常基类"""

    def __init__(self, message: str = "", *args):
        self.message = message
        super().__init__(message, *args)


class LLMTimeoutError(LLMError):
    """请求超时异常 - 可重试"""
    pass


class LLMRateLimitError(LLMError):
    """限流异常(429) - 可重试"""
    pass


class LLMServerError(LLMError):
    """服务端异常(5xx) - 可重试"""
    pass


class LLMAuthError(LLMError):
    """认证/授权异常 - 不可重试"""
    pass


class LLMValidationError(LLMError):
    """参数校验异常 - 不可重试"""
    pass


_RETRYABLE_TYPES = (LLMTimeoutError, LLMRateLimitError, LLMServerError)


def is_retryable(error: Exception) -> bool:
    """判断异常是否可重试"""
    return isinstance(error, _RETRYABLE_TYPES)
