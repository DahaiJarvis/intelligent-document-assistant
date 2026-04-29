"""MCP知识库管理工具

提供知识库的列表查询、创建和文档上传三项管理能力：
- kb_list: 查询知识库列表，支持分页
- kb_create: 创建新知识库
- kb_upload_document: 上传文档到知识库并自动解析索引
"""

import os
import asyncio
import json

from app.mcp_server.tools import mcp_tool
from app.mcp_server.server import run_with_context
from app.utils.logger import logger

VALID_ACCESS_LEVELS = {"personal", "department", "company"}
"""kb_create支持的访问级别集合

- personal: 个人知识库，仅创建者可访问
- department: 部门知识库，同部门成员可访问
- company: 公司知识库，全员可访问
"""

ALLOWED_UPLOAD_DIRS = None
"""允许上传文件的目录白名单（运行时初始化）

仅允许从上传目录和临时目录上传文件，防止路径遍历攻击。
"""


def _is_path_allowed(file_path: str, upload_dir: str) -> bool:
    """检查文件路径是否在允许的目录范围内

    安全策略：
    1. 解析真实路径（消除符号链接和..遍历）
    2. 仅允许上传目录和系统临时目录
    3. 防止路径遍历攻击和敏感文件读取

    Args:
        file_path: 待检查的文件路径
        upload_dir: 应用配置的上传目录

    Returns:
        True表示路径安全，False表示路径不在允许范围内
    """
    real_path = os.path.realpath(file_path)
    allowed_prefixes = [
        os.path.realpath(upload_dir),
        os.path.realpath("/tmp"),
    ]

    import tempfile
    allowed_prefixes.append(os.path.realpath(tempfile.gettempdir()))

    return any(real_path.startswith(prefix) for prefix in allowed_prefixes)


@mcp_tool(
    name="kb_list",
    description="获取知识库列表",
    version="1.0.0",
)
async def kb_list(
    owner_id: str = "",
    page: int = 1,
    per_page: int = 20,
) -> str:
    """获取知识库列表

    支持按所有者过滤和分页查询。
    MCP工具调用时使用admin角色，可查看所有知识库。

    Args:
        owner_id: 所有者用户ID（可选），为空时返回所有知识库
        page: 页码，从1开始，默认1
        per_page: 每页数量，默认20，范围[1,100]

    Returns:
        JSON格式字符串，包含知识库列表和分页信息
    """
    try:
        page = max(1, page)
        per_page = max(1, min(100, per_page))

        def _list():
            from app.services.knowledge_base_service import KnowledgeBaseService

            kb_service = KnowledgeBaseService()
            return kb_service.list_knowledge_bases(
                owner_id=owner_id or None,
                page=page,
                per_page=per_page,
                user_role="admin",
            )

        result = await asyncio.to_thread(run_with_context, _list)
        return json.dumps({"success": True, "result": result}, ensure_ascii=False)
    except Exception as e:
        logger.error("MCP kb_list failed: %s", str(e))
        return json.dumps(
            {"success": False, "result": f"查询失败: {str(e)}", "error": str(e)},
            ensure_ascii=False,
        )


@mcp_tool(
    name="kb_create",
    description="创建新知识库",
    version="1.0.0",
)
async def kb_create(
    name: str,
    description: str = "",
    access_level: str = "personal",
) -> str:
    """创建新知识库

    创建指定名称和访问级别的知识库，owner_id默认为mcp_system。

    Args:
        name: 知识库名称，不能为空
        description: 知识库描述（可选）
        access_level: 访问级别，可选值：
            - personal: 个人知识库（默认）
            - department: 部门知识库
            - company: 公司知识库

    Returns:
        JSON格式字符串，包含创建的知识库信息或错误信息
    """
    try:
        if not name.strip():
            return json.dumps(
                {
                    "success": False,
                    "result": "知识库名称不能为空",
                    "error": "invalid_name",
                },
                ensure_ascii=False,
            )

        if access_level not in VALID_ACCESS_LEVELS:
            return json.dumps(
                {
                    "success": False,
                    "result": f"不支持的访问级别: {access_level}，可选值: {', '.join(VALID_ACCESS_LEVELS)}",
                    "error": "invalid_access_level",
                },
                ensure_ascii=False,
            )

        def _create():
            from app.services.knowledge_base_service import KnowledgeBaseService

            kb_service = KnowledgeBaseService()
            return kb_service.create_knowledge_base(
                name=name,
                owner_id="mcp_system",
                description=description,
                access_level=access_level,
            )

        result = await asyncio.to_thread(run_with_context, _create)
        return json.dumps({"success": True, "result": result}, ensure_ascii=False)
    except Exception as e:
        logger.error("MCP kb_create failed: %s", str(e))
        return json.dumps(
            {"success": False, "result": f"创建失败: {str(e)}", "error": str(e)},
            ensure_ascii=False,
        )


@mcp_tool(
    name="kb_upload_document",
    description="上传文档到指定知识库并自动解析索引",
    version="1.0.0",
)
async def kb_upload_document(
    knowledge_base_id: str,
    file_path: str,
    user_id: str = "",
) -> str:
    """上传文档到指定知识库并自动解析索引

    安全策略：
    1. 验证文件路径存在性
    2. 检查文件路径是否在允许的目录范围内（上传目录/临时目录）
    3. 防止路径遍历攻击和敏感文件读取

    Args:
        knowledge_base_id: 目标知识库ID
        file_path: 文档文件路径，必须在允许的目录范围内
        user_id: 上传用户ID（可选），默认为mcp_system

    Returns:
        JSON格式字符串，包含上传结果或错误信息
    """
    try:
        if not os.path.exists(file_path):
            return json.dumps(
                {
                    "success": False,
                    "result": f"文件不存在: {file_path}",
                    "error": "file_not_found",
                },
                ensure_ascii=False,
            )

        from app.mcp_server.server import _flask_app

        if _flask_app is None:
            return json.dumps(
                {
                    "success": False,
                    "result": "MCP Server未初始化",
                    "error": "server_not_initialized",
                },
                ensure_ascii=False,
            )

        upload_dir = _flask_app.config.get("UPLOAD_DIR", "data/uploads")
        if not _is_path_allowed(file_path, upload_dir):
            logger.warning(
                "MCP kb_upload_document: file path outside allowed dirs: %s",
                file_path,
            )
            return json.dumps(
                {
                    "success": False,
                    "result": "文件路径不在允许的目录范围内",
                    "error": "invalid_path",
                },
                ensure_ascii=False,
            )

        def _upload():
            from app.services.knowledge_base_service import KnowledgeBaseService

            kb_service = KnowledgeBaseService()
            return kb_service.upload_document_from_path(
                kb_id=knowledge_base_id,
                file_path=file_path,
                user_id=user_id or "mcp_system",
            )

        result = await asyncio.to_thread(run_with_context, _upload)

        if result is None:
            return json.dumps(
                {"success": False, "result": "上传失败，请检查文件类型"},
                ensure_ascii=False,
            )
        return json.dumps({"success": True, "result": result}, ensure_ascii=False)
    except Exception as e:
        logger.error("MCP kb_upload_document failed: %s", str(e))
        return json.dumps(
            {"success": False, "result": f"上传失败: {str(e)}", "error": str(e)},
            ensure_ascii=False,
        )
