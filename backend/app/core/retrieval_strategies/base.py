from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class RetrievalStrategy(ABC):
    """
    检索策略抽象基类

    所有检索策略必须实现 retrieve 和 is_available 方法。
    新增检索路径只需实现此接口并注册到 DeepFusionRetriever。
    """

    @abstractmethod
    def retrieve(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        **kwargs,
    ) -> List[Dict[str, Any]]:
        """
        执行检索

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回结果数量
            **kwargs: 策略特定参数

        Returns:
            检索结果列表，每个结果包含id、content、metadata、score、source
        """
        ...

    @abstractmethod
    def is_available(self) -> bool:
        """检查当前策略是否可用（依赖服务是否就绪）"""
        ...

    @property
    def name(self) -> str:
        """策略名称，用于日志和权重配置"""
        return self.__class__.__name__

    @property
    def default_weight(self) -> float:
        """默认权重"""
        return 0.25
