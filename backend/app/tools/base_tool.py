"""
工具基类模块

本模块定义Agent工具的抽象基类，所有具体工具必须继承BaseTool并实现execute方法。

工具通过ToolAdapter适配后注册到AgentToolRegistry中，供Agent推理引擎调用。

工具实现规范：
1. 必须实现name、description属性和execute方法
2. execute方法返回包含success和result字段的字典
3. 可选实现validate_params方法进行参数校验
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional


class BaseTool(ABC):
    """
    工具基类 - 所有Agent工具的抽象基类

    定义统一的工具接口，所有具体工具必须实现execute方法。
    工具通过ToolAdapter适配后注册到AgentToolRegistry中。
    """

    @property
    @abstractmethod
    def name(self) -> str:
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        pass

    @abstractmethod
    def execute(self, **kwargs) -> Dict[str, Any]:
        """
        执行工具操作

        Args:
            **kwargs: 工具参数

        Returns:
            包含执行结果的字典，至少包含success和result字段
        """
        pass

    def validate_params(self, params: Dict[str, Any]) -> bool:
        return True
