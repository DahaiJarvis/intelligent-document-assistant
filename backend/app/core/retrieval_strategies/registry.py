from typing import Dict, Optional, Type

from app.core.retrieval_strategies.base import RetrievalStrategy
from app.utils.logger import logger


class StrategyRegistry:
    """
    检索策略注册表

    管理所有已注册的检索策略，支持动态注册和查询。
    新增检索策略只需实现 RetrievalStrategy 接口并调用 register() 注册。
    """

    _strategies: Dict[str, RetrievalStrategy] = {}

    @classmethod
    def register(cls, strategy: RetrievalStrategy) -> None:
        """注册检索策略"""
        name = strategy.name
        if name in cls._strategies:
            logger.warning("Overwriting existing strategy: %s", name)
        cls._strategies[name] = strategy
        logger.debug("Registered retrieval strategy: %s", name)

    @classmethod
    def get(cls, name: str) -> Optional[RetrievalStrategy]:
        """获取已注册的策略"""
        return cls._strategies.get(name)

    @classmethod
    def get_all(cls) -> Dict[str, RetrievalStrategy]:
        """获取所有已注册的策略"""
        return dict(cls._strategies)

    @classmethod
    def get_available(cls) -> Dict[str, RetrievalStrategy]:
        """获取所有可用的策略"""
        return {name: s for name, s in cls._strategies.items() if s.is_available()}

    @classmethod
    def unregister(cls, name: str) -> None:
        """注销策略"""
        if name in cls._strategies:
            del cls._strategies[name]

    @classmethod
    def clear(cls) -> None:
        """清空所有策略"""
        cls._strategies.clear()
