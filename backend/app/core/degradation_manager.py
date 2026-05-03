"""
降级管理器 - 管理各依赖的降级状态和恢复

功能：
1. 注册依赖及其降级策略
2. 检测故障并执行降级
3. 降级状态查询
4. 自动恢复检测
5. 降级事件记录
"""

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from app.utils.logger import logger


@dataclass
class DegradationResult:
    """降级结果"""
    degraded: bool = False
    fallback_used: str = ""
    degradation_flag: str = ""
    message: str = ""
    impact_level: str = "none"


class DegradationManager:
    """降级管理器"""

    def __init__(self):
        self._dependencies: Dict[str, Any] = {}
        self._states: Dict[str, Dict[str, Any]] = {}
        self._fail_counts: Dict[str, int] = {}
        self._event_callbacks: List[Callable] = []

    def register_dependency(self, name: str, strategy: Any) -> None:
        """注册依赖及其降级策略"""
        self._dependencies[name] = strategy
        self._states[name] = {
            "status": "normal",
            "degraded_at": None,
            "fallback": None,
            "fail_count": 0,
        }
        self._fail_counts[name] = 0

    def check_and_degrade(self, name: str, error: Exception) -> DegradationResult:
        """检测故障并执行降级"""
        strategy = self._dependencies.get(name)
        if strategy is None:
            return DegradationResult()

        self._fail_counts[name] = self._fail_counts.get(name, 0) + 1
        fail_count = self._fail_counts[name]

        if strategy.should_degrade(error, fail_count=fail_count):
            self._states[name] = {
                "status": "degraded",
                "degraded_at": time.time(),
                "fallback": name,
                "fail_count": fail_count,
            }

            result = DegradationResult(
                degraded=True,
                fallback_used=name,
                degradation_flag=f"{name}_fallback",
                message=strategy.get_impact_description(),
                impact_level="medium",
            )

            for callback in self._event_callbacks:
                try:
                    callback({
                        "event_type": "degraded",
                        "dependency": name,
                        "error": str(error),
                        "timestamp": time.time(),
                    })
                except Exception:
                    pass

            return result

        return DegradationResult()

    def is_degraded(self, name: str) -> bool:
        """检查依赖是否处于降级状态"""
        state = self._states.get(name, {})
        return state.get("status") == "degraded"

    def get_status(self) -> Dict[str, Any]:
        """获取所有依赖的状态"""
        result = {}
        for name, state in self._states.items():
            result[name] = {
                "status": state.get("status", "normal"),
                "degraded_at": state.get("degraded_at"),
                "fallback": state.get("fallback"),
            }
        return result

    def try_recover(self, name: str) -> bool:
        """尝试恢复降级的依赖"""
        strategy = self._dependencies.get(name)
        if strategy is None:
            return False

        if not self.is_degraded(name):
            return True

        if strategy.check_recovery():
            self._states[name] = {
                "status": "normal",
                "degraded_at": None,
                "fallback": None,
                "fail_count": 0,
            }
            self._fail_counts[name] = 0
            return True

        return False
