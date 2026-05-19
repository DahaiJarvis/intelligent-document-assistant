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

使用示例：
    registry = AgentToolRegistry()
    metadata = ToolMetadata(
        name="web_search",
        description="联网搜索工具",
        category="utility"
    )
    adapter = ToolAdapter(web_search_tool, metadata)
    registry.register(adapter)
    
    # 获取用户可用的工具
    tools = registry.get_langchain_tools(user_id="user123", user_role="user")
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from app.tools.base_tool import BaseTool
from app.utils.logger import logger


@dataclass
class ToolMetadata:
    """
    工具元数据 - 描述工具的属性和权限信息

    使用dataclass装饰器自动生成__init__、__repr__等方法。
    元数据用于：
    1. LLM理解工具用途：description字段供LLM决策是否调用
    2. 参数生成：parameters_schema指导LLM生成正确的调用参数
    3. 权限控制：requires_auth和allowed_roles控制访问权限

    Attributes:
        name: 工具名称，全局唯一标识，用于工具查找和调用
        description: 工具描述，供LLM理解工具用途，应清晰说明功能和适用场景
        category: 工具类别，用于分类管理
            - rag: RAG检索类工具（知识库搜索、文档查询等）
            - enterprise: 企业系统类工具（CRM、OA、ERP等）
            - utility: 通用工具类（联网搜索、计算器、翻译等）
            - data: 数据处理类工具（数据分析、报表生成等）
        version: 版本号，用于版本管理和兼容性检查
        parameters_schema: 参数JSON Schema，供LLM生成调用参数
            格式遵循JSON Schema规范，包含type、properties、required等字段
        requires_auth: 是否需要认证才能使用
            True时，未登录用户无法使用该工具
        allowed_roles: 允许使用的角色列表
            默认["user", "admin"]，可限制为["admin"]仅管理员可用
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

    内部状态：
        _tool: BaseTool实例，实际执行工具逻辑
        _metadata: ToolMetadata实例，存储工具元数据

    使用示例：
        adapter = ToolAdapter(my_tool, metadata)
        result = adapter.execute(query="test")
        langchain_tool = adapter.to_langchain_tool()
    """

    def __init__(self, tool_instance: BaseTool, metadata: ToolMetadata):
        """
        初始化工具适配器

        Args:
            tool_instance: BaseTool实例，实现具体工具逻辑
            metadata: ToolMetadata实例，包含工具元数据
        """
        self._tool = tool_instance
        self._metadata = metadata

    @property
    def metadata(self) -> ToolMetadata:
        """
        获取工具元数据

        Returns:
            ToolMetadata实例
        """
        return self._metadata

    def execute(self, **kwargs) -> Any:
        """
        执行工具

        直接调用BaseTool的execute方法，传入所有关键字参数。

        Args:
            **kwargs: 工具执行参数

        Returns:
            工具执行结果
        """
        return self._tool.execute(**kwargs)

    def to_langchain_tool(self) -> Dict[str, Any]:
        """
        转换为LangChain Tool格式，供Agent调用

        LangChain Tool接口要求：
        - name: 工具名称
        - description: 工具描述
        - func: 执行函数
        - args_schema: 参数Schema（可选）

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

    内部状态：
        _tools: 工具名称到ToolAdapter的映射字典

    使用示例：
        registry = AgentToolRegistry()
        registry.register(adapter)
        
        # 检查权限
        if registry.check_permission("web_search", user_id="123", user_role="user"):
            tool = registry.get_tool("web_search")
            result = tool.execute(query="test")
    """

    def __init__(self):
        """
        初始化工具注册表

        创建空的工具字典，后续通过register方法添加工具。
        """
        self._tools: Dict[str, ToolAdapter] = {}

    def register(self, adapter: ToolAdapter) -> None:
        """
        注册工具到注册表

        将工具适配器按名称存入字典，名称作为唯一标识。
        如果同名工具已存在，将覆盖旧工具。

        Args:
            adapter: 工具适配器实例
        """
        self._tools[adapter.metadata.name] = adapter
        logger.debug("Registered tool: %s (%s)", adapter.metadata.name, adapter.metadata.category)

    def unregister(self, name: str) -> None:
        """
        注销工具

        从注册表中移除指定名称的工具。
        如果工具不存在，静默忽略。

        Args:
            name: 工具名称
        """
        self._tools.pop(name, None)

    def get_tool(self, name: str) -> Optional[ToolAdapter]:
        """
        获取指定工具

        Args:
            name: 工具名称

        Returns:
            ToolAdapter实例，如果工具不存在返回None
        """
        return self._tools.get(name)

    def get_all_tools(self) -> Dict[str, ToolAdapter]:
        """
        获取所有注册的工具

        返回字典的副本，避免外部修改影响内部状态。

        Returns:
            工具名称到ToolAdapter的映射字典
        """
        return dict(self._tools)

    def get_tools_by_category(self, category: str) -> List[ToolAdapter]:
        """
        按类别获取工具

        遍历所有工具，筛选出指定类别的工具。

        Args:
            category: 工具类别（rag/enterprise/utility/data）

        Returns:
            该类别下的ToolAdapter列表
        """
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
            user_id: 用户ID，用于认证检查
            user_role: 用户角色，用于角色权限检查

        Returns:
            是否有权限
        """
        # 检查1：工具是否存在
        adapter = self._tools.get(tool_name)
        if not adapter:
            # 工具不存在，无权限
            return False
        
        # 获取工具元数据
        meta = adapter.metadata
        
        # 检查2：工具是否需要认证
        # requires_auth=True时，必须有user_id才能使用
        if meta.requires_auth and not user_id:
            # 需要认证但用户未登录，无权限
            return False
        
        # 检查3：用户角色是否在允许列表中
        # allowed_roles定义了可以使用该工具的角色列表
        if user_role and user_role not in meta.allowed_roles:
            # 用户角色不在允许列表中，无权限
            return False
        
        # 所有检查通过，有权限
        return True

    def get_langchain_tools(self, user_id: Optional[str] = None, user_role: Optional[str] = None) -> List[Dict]:
        """
        获取用户有权使用的所有工具的LangChain格式

        遍历所有工具，检查权限后转换为LangChain格式。

        Args:
            user_id: 用户ID
            user_role: 用户角色

        Returns:
            LangChain Tool格式列表，每个元素是一个字典
        """
        # 存储用户有权限使用的工具
        tools = []
        
        # 遍历所有注册的工具
        for name, adapter in self._tools.items():
            # 检查用户是否有权限使用该工具
            if self.check_permission(name, user_id, user_role):
                # 有权限，转换为LangChain格式并添加到列表
                tools.append(adapter.to_langchain_tool())
        
        return tools

    def get_tool_descriptions(self, user_id: Optional[str] = None, user_role: Optional[str] = None) -> str:
        """
        获取工具描述文本，供LLM理解可用工具

        生成格式化的工具描述字符串，包含：
        - 工具名称和描述
        - 参数列表（如果有）

        示例输出：
        - web_search: 联网搜索工具 (参数: query: 搜索关键词)
        - knowledge_base_search: 知识库搜索工具 (参数: query: 查询内容, kb_id: 知识库ID)

        Args:
            user_id: 用户ID
            user_role: 用户角色

        Returns:
            格式化的工具描述字符串
        """
        # 存储工具描述行
        descriptions = []
        
        # 遍历所有注册的工具
        for name, adapter in self._tools.items():
            # 检查用户是否有权限使用该工具
            if self.check_permission(name, user_id, user_role):
                # 获取工具元数据
                meta = adapter.metadata
                # 构建基本描述：工具名称 + 描述
                desc = f"- {meta.name}: {meta.description}"
                
                # 如果有参数Schema，添加参数说明
                if meta.parameters_schema:
                    # 获取参数属性字典
                    params = meta.parameters_schema.get("properties", {})
                    if params:
                        # 格式化参数列表：参数名: 参数描述
                        param_strs = [f"{k}: {v.get('description', '')}" for k, v in params.items()]
                        desc += f" (参数: {', '.join(param_strs)})"
                
                # 添加到描述列表
                descriptions.append(desc)
        
        # 用换行符连接所有描述
        return "\n".join(descriptions)
