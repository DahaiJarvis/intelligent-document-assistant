"""
Agent工具注册表模块

本模块管理Agent可调用的所有工具，提供统一的注册、发现、权限校验和格式转换接口。

核心组件：
- ToolMetadata: 工具元数据，描述工具的属性、参数和权限
- ToolAdapter: 工具适配器，桥接现有BaseTool和LangChain Tool接口
- AgentToolRegistry: 工具注册表，管理工具的注册、查询和权限校验

设计模式：
- 适配器模式：ToolAdapter将BaseTool适配为LangChain Tool格式
- 注册表模式：AgentToolRegistry集中管理所有工具

工具分类：
- rag: RAG检索类工具（知识库搜索等）
- enterprise: 企业系统类工具（CRM、OA等）
- utility: 通用工具类（联网搜索等）
- data: 数据处理类工具
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from app.tools.base_tool import BaseTool
from app.utils.logger import logger


@dataclass
class ToolMetadata:
    """
    工具元数据 - 描述工具的属性和权限信息

    Attributes:
        name: 工具名称，全局唯一标识
        description: 工具描述，供LLM理解工具用途
        category: 工具类别（rag/enterprise/utility/data）
        version: 版本号
        parameters_schema: 参数JSON Schema，供LLM生成调用参数
        requires_auth: 是否需要认证才能使用
        allowed_roles: 允许使用的角色列表
    """
    name: str
    description: str
    category: str
    version: str = "1.0.0"
    parameters_schema: Dict[str, Any] = field(default_factory=dict)
    requires_auth: bool = False
    allowed_roles: List[str] = field(default_factory=lambda: ["user", "admin"])


class ToolAdapter:
    """
    工具适配器 - 桥接现有BaseTool和LangChain Tool

    设计模式：适配器模式

    好处：
    1. 解耦：现有BaseTool无需修改即可接入Agent
    2. 统一接口：所有工具通过ToolAdapter暴露一致的执行接口
    3. 权限控制：ToolMetadata携带权限信息，注册表统一校验
    4. 可扩展：新增工具只需实现BaseTool + 注册ToolAdapter
    """

    def __init__(self, tool_instance: BaseTool, metadata: ToolMetadata):
        self._tool = tool_instance
        self._metadata = metadata

    @property
    def metadata(self) -> ToolMetadata:
        return self._metadata

    def execute(self, **kwargs) -> Any:
        return self._tool.execute(**kwargs)

    def to_langchain_tool(self) -> Dict[str, Any]:
        """
        转换为LangChain Tool格式，供Agent调用

        Returns:
            符合LangChain Tool接口规范的字典
        """
        return {
            "name": self._metadata.name,
            "description": self._metadata.description,
            "func": self._tool.execute,
            "args_schema": self._metadata.parameters_schema,
        }


class AgentToolRegistry:
    """
    Agent专用工具注册表 - 管理所有可用的Agent工具

    核心职责：
    1. 工具注册与发现：维护工具名称到适配器的映射
    2. 权限校验：根据用户角色和工具权限决定是否允许调用
    3. LangChain桥接：将所有工具转换为LangChain格式供Agent使用
    4. 分类查询：按类别筛选工具
    """

    def __init__(self):
        self._tools: Dict[str, ToolAdapter] = {}

    def register(self, adapter: ToolAdapter) -> None:
        """
        注册工具到注册表

        Args:
            adapter: 工具适配器实例
        """
        self._tools[adapter.metadata.name] = adapter
        logger.debug("Registered tool: %s (%s)", adapter.metadata.name, adapter.metadata.category)

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)

    def get_tool(self, name: str) -> Optional[ToolAdapter]:
        return self._tools.get(name)

    def get_all_tools(self) -> Dict[str, ToolAdapter]:
        return dict(self._tools)

    def get_tools_by_category(self, category: str) -> List[ToolAdapter]:
        return [
            adapter for adapter in self._tools.values()
            if adapter.metadata.category == category
        ]

    def check_permission(
        self, tool_name: str, user_id: Optional[str] = None, user_role: Optional[str] = None
    ) -> bool:
        """
        权限检查 - 验证用户是否有权使用该工具

        检查逻辑：
        1. 工具是否存在
        2. 工具是否需要认证，需要时用户ID不能为空
        3. 用户角色是否在工具允许的角色列表中

        Args:
            tool_name: 工具名称
            user_id: 用户ID
            user_role: 用户角色

        Returns:
            是否有权限
        """
        adapter = self._tools.get(tool_name)
        if not adapter:
            return False
        meta = adapter.metadata
        if meta.requires_auth and not user_id:
            return False
        if user_role and user_role not in meta.allowed_roles:
            return False
        return True

    def get_langchain_tools(self, user_id: Optional[str] = None, user_role: Optional[str] = None) -> List[Dict]:
        """
        获取用户有权使用的所有工具的LangChain格式

        Args:
            user_id: 用户ID
            user_role: 用户角色

        Returns:
            LangChain Tool格式列表
        """
        tools = []
        for name, adapter in self._tools.items():
            if self.check_permission(name, user_id, user_role):
                tools.append(adapter.to_langchain_tool())
        return tools

    def get_tool_descriptions(self, user_id: Optional[str] = None, user_role: Optional[str] = None) -> str:
        """
        获取工具描述文本，供LLM理解可用工具

        Returns:
            格式化的工具描述字符串
        """
        descriptions = []
        for name, adapter in self._tools.items():
            if self.check_permission(name, user_id, user_role):
                meta = adapter.metadata
                desc = f"- {meta.name}: {meta.description}"
                if meta.parameters_schema:
                    params = meta.parameters_schema.get("properties", {})
                    if params:
                        param_strs = [f"{k}: {v.get('description', '')}" for k, v in params.items()]
                        desc += f" (参数: {', '.join(param_strs)})"
                descriptions.append(desc)
        return "\n".join(descriptions)
