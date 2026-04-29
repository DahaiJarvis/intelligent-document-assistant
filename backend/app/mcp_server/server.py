"""MCP Server核心模块

基于FastMCP框架实现的MCP Server，提供知识库检索、文档处理等工具的SSE接入能力。

架构设计：
- MCP Server独立运行在单独端口（默认9010），通过SSE协议与Agent通信
- 复用Flask应用上下文，共享数据库连接和核心服务单例
- 支持API Key认证，生产环境强制要求配置

启动模式：
- python run.py api   : 仅启动Flask REST API
- python run.py mcp   : 仅启动MCP Server
- python run.py all   : 同时启动两者
"""

import os
import threading
from mcp.server.fastmcp import FastMCP

from app import create_app
from app.core.deep_fusion_retriever import DeepFusionRetriever
from app.core.document_processor import DocumentProcessor
from app.core.multimodal_service import MultiModalService
from app.core.llm_client import LLMClient
from app.utils.logger import logger

mcp = FastMCP(
    "knowledge-mcp-server",
    host="0.0.0.0",
    port=int(os.environ.get("MCP_PORT", 9010)),
)

_flask_app = None
"""Flask应用实例，由init_mcp_server初始化，供工具函数获取应用上下文"""

_app_lock = threading.Lock()
"""Flask应用实例的线程安全锁，防止并发初始化"""


def init_mcp_server():
    """初始化MCP Server

    初始化流程：
    1. 创建Flask应用实例并预初始化核心单例服务
    2. 执行生产环境认证配置检查
    3. 挂载API Key认证中间件到SSE应用
    4. 导入并注册所有MCP工具

    注意：此函数必须在MCP Server启动前调用，且仅应调用一次。
    """
    global _flask_app

    with _app_lock:
        if _flask_app is not None:
            logger.warning("MCP Server already initialized, skipping")
            return

        _flask_app = create_app()

        with _flask_app.app_context():
            DeepFusionRetriever.get_instance()
            DocumentProcessor.get_instance()
            MultiModalService.get_instance()
            LLMClient.get_instance()
            logger.info("MCP Server core services pre-initialized")

    from app.mcp_server.auth import enforce_production_auth, MCPAuthMiddleware
    enforce_production_auth()

    sse_app = mcp.sse_app()
    sse_app.add_middleware(MCPAuthMiddleware)

    import app.mcp_server.tools.knowledge
    import app.mcp_server.tools.document
    import app.mcp_server.tools.search
    import app.mcp_server.tools.multimodal
    import app.mcp_server.tools.report
    import app.mcp_server.tools.kb

    from app.mcp_server.tools import register_all_tools
    register_all_tools(mcp, _flask_app)

    logger.info(
        "MCP Server initialized on port %d with API Key authentication",
        int(os.environ.get("MCP_PORT", 9010)),
    )


def run_with_context(func, *args, **kwargs):
    """在Flask应用上下文中执行同步函数

    MCP工具函数运行在asyncio事件循环中，无法直接访问Flask的
    应用上下文（SQLAlchemy等依赖应用上下文）。此函数通过
    with语句进入Flask应用上下文后执行目标函数。

    Args:
        func: 需要在Flask上下文中执行的同步函数
        *args: 位置参数，透传给func
        **kwargs: 关键字参数，透传给func

    Returns:
        func的返回值

    Raises:
        RuntimeError: Flask应用未初始化时抛出
    """
    if _flask_app is None:
        raise RuntimeError(
            "Flask app not initialized. Call init_mcp_server() first."
        )
    with _flask_app.app_context():
        return func(*args, **kwargs)
