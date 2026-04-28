"""MCP Server模块

提供基于FastMCP框架的MCP Server实现，支持SSE传输协议。
通过init_mcp_server初始化服务，mcp实例用于启动SSE服务。
"""

from app.mcp_server.server import mcp, init_mcp_server

__all__ = ["mcp", "init_mcp_server"]
