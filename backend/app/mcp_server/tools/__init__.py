"""MCP工具声明式注册框架

提供声明式的工具注册机制，通过@mcp_tool装饰器将工具函数注册到全局注册表，
再由register_all_tools统一注册到FastMCP实例。

设计原则：
- 声明式注册：工具定义与注册分离，装饰器仅负责声明，不依赖FastMCP实例
- 配置化过滤：通过MCP_ENABLED_TOOLS环境变量控制启用哪些工具
- 元数据管理：每个工具携带版本号、废弃标记、替代工具等元数据
"""

import os
from typing import Dict, Any, Callable, Optional, List

from app.utils.logger import logger

MCP_TOOL_REGISTRY: Dict[str, Dict[str, Any]] = {}
"""MCP工具全局注册表

键为工具名称，值为工具元数据字典，包含：
- func: 工具函数（Callable）
- description: 工具描述（str）
- version: 工具版本号（str），语义化版本格式
- deprecated: 是否已废弃（bool）
- successor: 废弃后的替代工具名（Optional[str]）
"""


def mcp_tool(
    name: str,
    description: str,
    version: str = "1.0.0",
    deprecated: bool = False,
    successor: Optional[str] = None,
):
    """MCP工具声明式注册装饰器

    将工具函数及其元数据注册到MCP_TOOL_REGISTRY全局注册表。
    装饰器仅负责声明，不执行实际的FastMCP注册。

    Args:
        name: 工具名称，需全局唯一，建议使用snake_case命名
        description: 工具功能描述，供Agent理解工具用途
        version: 工具版本号，默认"1.0.0"，遵循语义化版本规范
        deprecated: 是否已废弃，废弃工具会在注册时输出警告日志
        successor: 废弃后的替代工具名，为废弃工具提供迁移指引

    Returns:
        装饰器函数，原样返回被装饰的函数

    Example:
        @mcp_tool(name="knowledge_search", description="知识库检索")
        async def knowledge_search(query: str, knowledge_base_id: str) -> str:
            ...
    """

    def decorator(func: Callable) -> Callable:
        MCP_TOOL_REGISTRY[name] = {
            "func": func,
            "description": description,
            "version": version,
            "deprecated": deprecated,
            "successor": successor,
        }
        return func

    return decorator


def register_all_tools(mcp_instance, flask_app_instance):
    """注册所有MCP工具到FastMCP实例

    遍历MCP_TOOL_REGISTRY中的工具，根据MCP_ENABLED_TOOLS配置
    过滤后注册到FastMCP实例。废弃工具会记录警告日志但仍可注册。

    Args:
        mcp_instance: FastMCP实例，调用其add_tool方法注册工具
        flask_app_instance: Flask应用实例（保留参数，供未来扩展）
    """
    enabled_tools = os.environ.get("MCP_ENABLED_TOOLS", "")
    enabled_set: Optional[set] = set(enabled_tools.split(",")) if enabled_tools else None

    registered_count = 0
    for tool_name, tool_info in MCP_TOOL_REGISTRY.items():
        if enabled_set and tool_name not in enabled_set:
            logger.info(
                "MCP tool '%s' disabled by MCP_ENABLED_TOOLS config", tool_name
            )
            continue

        if tool_info["deprecated"]:
            logger.warning(
                "MCP tool '%s' is deprecated, successor: %s",
                tool_name,
                tool_info.get("successor", "none"),
            )

        mcp_instance.add_tool(tool_info["func"], name=tool_name)
        registered_count += 1

    logger.info("Registered %d MCP tools from registry", registered_count)


def get_tool_manifest() -> List[Dict[str, Any]]:
    """返回MCP工具清单

    供兼容性检查端点（/api/monitoring/compatibility）使用，
    返回所有已注册工具的元数据摘要，不包含函数引用。

    Returns:
        工具元数据列表，每项包含name/version/description/deprecated/successor
    """
    return [
        {
            "name": name,
            "version": info["version"],
            "description": info["description"],
            "deprecated": info["deprecated"],
            "successor": info.get("successor"),
        }
        for name, info in MCP_TOOL_REGISTRY.items()
    ]
