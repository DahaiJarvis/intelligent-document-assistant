"""
熔断器(Circuit Breaker)实现

状态机：
    closed -> open: 连续失败次数达到failure_threshold
    open -> half_open: 超过recovery_timeout时间后
    half_open -> closed: 探测成功
    half_open -> open: 探测失败

线程安全：使用threading.Lock保护状态变更
"""

import time
import threading
from typing import Any, Callable


class CircuitBreakerOpenError(Exception):
    """熔断器打开时调用被拒绝"""
    pass


class CircuitBreaker:
    """
    熔断器 - 防止向故障服务持续发送请求

    Args:
        failure_threshold: 连续失败次数阈值，达到后转为open
        recovery_timeout: open状态恢复超时(秒)，超时后转为half_open
    """

    def __init__(self, failure_threshold: int = 5, recovery_timeout: float = 30.0):
        self._failure_threshold = failure_threshold
        self._recovery_timeout = recovery_timeout
        self._state = "closed"
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time: float = 0.0
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        """返回当前状态: closed/open/half_open"""
        with self._lock:
            if self._state == "open":
                if time.time() - self._last_failure_time >= self._recovery_timeout:
                    self._state = "half_open"
            return self._state

    @property
    def failure_threshold(self) -> int:
        return self._failure_threshold

    @property
    def recovery_timeout(self) -> float:
        return self._recovery_timeout

    def record_success(self) -> None:
        """记录一次成功调用"""
        with self._lock:
            self._failure_count = 0
            self._success_count += 1
            if self._state == "half_open":
                self._state = "closed"

    def record_failure(self) -> None:
        """记录一次失败调用"""
        with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.time()
            if self._state == "half_open":
                self._state = "open"
            elif self._failure_count >= self._failure_threshold:
                self._state = "open"

    def call(self, func: Callable, *args, **kwargs) -> Any:
        """
        通过熔断器执行函数

        - closed: 正常执行
        - open: 抛出CircuitBreakerOpenError
        - half_open: 允许一次探测调用

        Raises:
            CircuitBreakerOpenError: 熔断器打开时
        """
        current_state = self.state
        if current_state == "open":
            raise CircuitBreakerOpenError(
                f"Circuit breaker is open, rejecting call"
            )

        try:
            result = func(*args, **kwargs)
            self.record_success()
            return result
        except Exception as e:
            self.record_failure()
            raise

    def reset(self) -> None:
        """重置熔断器到closed状态"""
        with self._lock:
            self._state = "closed"
            self._failure_count = 0
            self._success_count = 0
            self._last_failure_time = 0.0
