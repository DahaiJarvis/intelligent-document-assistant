"""MCP文档处理工具

提供文档解析、智能摘要和文档对比三项核心能力：
- document_parse: 解析文档文件，提取文本和元数据
- document_summary: 生成文档摘要，支持多种模式
- document_compare: 对比两份文档的异同
"""

import os
import asyncio
import json

from app.mcp_server.tools import mcp_tool
from app.mcp_server.server import run_with_context
from app.core.document_processor import DocumentProcessor
from app.utils.logger import logger

VALID_SUMMARY_MODES = {"brief", "detailed", "key_points"}
"""document_summary支持的摘要模式集合

- brief: 简要摘要，1-2句话概括
- detailed: 详细摘要，包含主要观点和论据
- key_points: 关键要点，以列表形式提取核心信息
"""


@mcp_tool(
    name="document_parse",
    description="解析文档文件，提取文本内容和元数据，支持PDF/Word/Excel/Markdown/TXT/CSV",
    version="1.0.0",
)
async def document_parse(
    file_path: str,
    file_type: str = "",
) -> str:
    """解析文档文件，提取文本内容和元数据

    支持的文件格式：PDF、Word(docx/doc)、Excel(xlsx/xls)、
    Markdown、TXT、CSV。file_type为空时根据文件扩展名自动检测。

    Args:
        file_path: 文档文件的绝对路径或相对路径
        file_type: 文件类型（可选），如"pdf"/"docx"等，为空时自动检测

    Returns:
        JSON格式字符串，成功时包含：
        - success: True
        - result: 解析结果（含text和metadata）
        失败时包含success=False和error信息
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

        def _parse():
            processor = DocumentProcessor.get_instance()
            ext = file_type or file_path.rsplit(".", 1)[-1].lower()
            return processor.parse_document(file_path, ext)

        result = await asyncio.to_thread(run_with_context, _parse)
        return json.dumps({"success": True, "result": result}, ensure_ascii=False)
    except Exception as e:
        logger.error("MCP document_parse failed: %s", str(e))
        return json.dumps(
            {"success": False, "result": f"解析失败: {str(e)}", "error": str(e)},
            ensure_ascii=False,
        )


@mcp_tool(
    name="document_summary",
    description="生成文档智能摘要，支持brief/detailed/key_points三种模式",
    version="1.0.0",
)
async def document_summary(
    content: str,
    mode: str = "detailed",
    query: str = "",
) -> str:
    """生成文档智能摘要

    根据指定模式对文档内容生成摘要，可选关注特定问题。
    mode参数控制摘要的详细程度和格式。

    Args:
        content: 文档文本内容
        mode: 摘要模式，可选值：
            - brief: 简要摘要，1-2句话概括核心内容
            - detailed: 详细摘要，包含主要观点和论据（默认）
            - key_points: 关键要点，以编号列表提取核心信息
        query: 用户关注点（可选），摘要将侧重于此问题

    Returns:
        JSON格式字符串，包含摘要结果或错误信息
    """
    try:
        if mode not in VALID_SUMMARY_MODES:
            return json.dumps(
                {
                    "success": False,
                    "result": f"不支持的摘要模式: {mode}，可选值: {', '.join(VALID_SUMMARY_MODES)}",
                    "error": "invalid_mode",
                },
                ensure_ascii=False,
            )

        def _summary():
            from app.tools.document_tools import DocumentSummaryTool

            tool = DocumentSummaryTool()
            return tool.execute(content=content, mode=mode, query=query)

        result = await asyncio.to_thread(run_with_context, _summary)
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        logger.error("MCP document_summary failed: %s", str(e))
        return json.dumps(
            {"success": False, "result": f"摘要失败: {str(e)}", "error": str(e)},
            ensure_ascii=False,
        )


@mcp_tool(
    name="document_compare",
    description="对比两份文档的异同，分析核心观点、数据、方法和结论的差异",
    version="1.0.0",
)
async def document_compare(
    content_a: str,
    content_b: str,
    focus: str = "",
) -> str:
    """对比两份文档的异同

    从核心观点、数据、方法和结论四个维度对比两份文档，
    可指定关注点聚焦对比范围。

    Args:
        content_a: 文档A的文本内容
        content_b: 文档B的文本内容
        focus: 对比关注点（可选），如"方法论差异"、"数据一致性"等

    Returns:
        JSON格式字符串，包含对比分析结果或错误信息
    """
    try:

        def _compare():
            from app.tools.document_tools import DocumentCompareTool

            tool = DocumentCompareTool()
            return tool.execute(
                content_a=content_a, content_b=content_b, focus=focus
            )

        result = await asyncio.to_thread(run_with_context, _compare)
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        logger.error("MCP document_compare failed: %s", str(e))
        return json.dumps(
            {"success": False, "result": f"对比失败: {str(e)}", "error": str(e)},
            ensure_ascii=False,
        )
