"""MCP互联网搜索工具

提供互联网实时搜索能力，基于Tavily搜索API获取最新资讯、新闻和实时数据。
适用于知识库中无法覆盖的实时信息查询场景。
"""

import asyncio
import json

from app.mcp_server.tools import mcp_tool
from app.mcp_server.server import run_with_context
from app.utils.logger import logger


@mcp_tool(
    name="web_search",
    description="搜索互联网获取实时信息，适用于最新资讯、新闻、实时数据等查询",
    version="1.0.0",
)
async def web_search(query: str) -> str:
    """搜索互联网获取实时信息

    基于Tavily搜索API执行互联网搜索，返回与查询最相关的网页结果。
    适用于知识库中未覆盖的实时信息、最新新闻、实时数据等查询场景。

    Args:
        query: 搜索关键词或自然语言查询

    Returns:
        JSON格式字符串，包含搜索结果列表或错误信息
    """
    try:

        def _search():
            from app.tools.web_search import WebSearchTool

            tool = WebSearchTool()
            return tool.execute(query=query)

        result = await asyncio.to_thread(run_with_context, _search)
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        logger.error("MCP web_search failed: %s", str(e))
        return json.dumps(
            {"success": False, "result": f"搜索失败: {str(e)}", "error": str(e)},
            ensure_ascii=False,
        )
