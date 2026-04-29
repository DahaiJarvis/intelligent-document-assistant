"""MCP Server API Key认证模块

提供MCP Server的API Key认证机制，支持两种配置模式：
1. 单Key模式：通过MCP_API_KEY环境变量配置，向后兼容
2. 多Key模式：通过MCP_API_KEYS环境变量配置JSON格式，支持细粒度权限控制

安全策略：
- 生产环境强制要求配置API Key，否则启动失败
- 开发环境未配置Key时自动降级为开发模式（跳过认证）
- 每个Key可配置独立的权限列表和速率限制
"""

import os
import json
from typing import Dict, Optional

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.utils.logger import logger


MCP_API_KEYS: Dict[str, Dict] = {}
"""已加载的API Key映射表

键为API Key字符串，值为调用方信息字典，包含：
- name: 调用方名称
- permissions: 允许访问的工具列表，["*"]表示全部
- rate_limit: 速率限制，格式为"次数/时间窗口"
"""


def _load_api_keys():
    """从环境变量加载API Key配置

    优先级：
    1. MCP_API_KEYS（JSON格式，支持多Key和细粒度权限）
    2. MCP_API_KEY（单Key模式，向后兼容）

    多Key格式示例：
    {
        "key1": {"name": "agent1", "permissions": ["*"], "rate_limit": "100/minute"},
        "key2": {"name": "agent2", "permissions": ["knowledge_search"], "rate_limit": "50/minute"}
    }
    """
    global MCP_API_KEYS

    keys_json = os.environ.get("MCP_API_KEYS", "")
    if keys_json:
        try:
            MCP_API_KEYS = json.loads(keys_json)
            logger.info(
                "Loaded %d MCP API keys from MCP_API_KEYS", len(MCP_API_KEYS)
            )
            return
        except json.JSONDecodeError as e:
            logger.warning(
                "Failed to parse MCP_API_KEYS: %s, falling back to MCP_API_KEY",
                str(e),
            )

    current_key = os.environ.get("MCP_API_KEY", "")
    if current_key:
        MCP_API_KEYS[current_key] = {
            "name": "default",
            "permissions": ["*"],
            "rate_limit": "100/minute",
        }
        logger.info("Loaded single MCP API key from MCP_API_KEY")


_load_api_keys()


def validate_mcp_api_key(api_key: str) -> Optional[Dict]:
    """验证MCP API Key并返回调用方信息

    验证流程：
    1. 若未配置任何Key（开发模式），返回dev权限并记录警告
    2. 若Key存在于已加载映射表中，返回对应的调用方信息
    3. 若Key不存在，返回None表示验证失败

    Args:
        api_key: 请求中携带的API Key（来自X-MCP-API-Key请求头）

    Returns:
        验证通过返回调用方信息字典（含name/permissions/rate_limit），
        验证失败返回None
    """
    if not MCP_API_KEYS:
        logger.warning(
            "MCP_API_KEY not configured, skipping authentication (development mode)"
        )
        return {"name": "dev", "permissions": ["*"], "rate_limit": "1000/minute"}

    key_info = MCP_API_KEYS.get(api_key)
    if key_info:
        logger.debug("MCP API Key validated for: %s", key_info["name"])
        return key_info

    logger.warning("Invalid MCP API Key attempt")
    return None


def check_tool_permission(key_info: Dict, tool_name: str) -> bool:
    """检查API Key是否有权限调用指定工具

    权限判断逻辑：
    - permissions中包含"*"通配符，表示拥有所有工具的访问权限
    - 否则检查tool_name是否在permissions列表中

    Args:
        key_info: validate_mcp_api_key返回的调用方信息字典
        tool_name: 待调用的工具名称

    Returns:
        True表示有权限，False表示无权限
    """
    permissions = key_info.get("permissions", [])
    if "*" in permissions:
        return True
    return tool_name in permissions


def enforce_production_auth():
    """生产环境强制检查API Key配置

    生产环境（FLASK_ENV=production）下，MCP_API_KEY或MCP_API_KEYS
    必须至少配置一项，否则抛出RuntimeError阻止服务启动。
    防止部署时遗漏配置导致MCP Server在无认证状态下暴露。
    """
    env = os.environ.get("FLASK_ENV", "development")
    if env != "development" and not MCP_API_KEYS:
        raise RuntimeError(
            "MCP_API_KEY or MCP_API_KEYS must be configured in production environment. "
            "Set MCP_API_KEY=<your-key> or MCP_API_KEYS='<json>' in environment variables."
        )


class MCPAuthMiddleware(BaseHTTPMiddleware):
    """MCP Server SSE连接认证中间件

    拦截SSE连接（/sse）和消息（/messages）端点的请求，
    从X-MCP-API-Key请求头中提取API Key进行验证。

    验证通过：将调用方信息注入request.state.mcp_key_info
    验证失败：返回401 JSON响应，拒绝连接
    """

    async def dispatch(self, request: Request, call_next):
        """请求拦截与认证处理

        仅对SSE相关端点（/sse、/messages）进行认证检查，
        其他路径直接放行。

        Args:
            request: Starlette请求对象
            call_next: 下一个中间件/处理函数

        Returns:
            认证通过返回后续处理结果，失败返回401响应
        """
        if request.url.path in ("/sse", "/messages"):
            api_key = request.headers.get("X-MCP-API-Key", "")
            key_info = validate_mcp_api_key(api_key)

            if key_info is None:
                client_host = request.client.host if request.client else "unknown"
                logger.warning(
                    "MCP SSE connection rejected: invalid API Key from %s",
                    client_host,
                )
                return JSONResponse(
                    {
                        "error": "Unauthorized",
                        "message": "Invalid or missing MCP API Key",
                    },
                    status_code=401,
                )

            request.state.mcp_key_info = key_info

        response = await call_next(request)
        return response
