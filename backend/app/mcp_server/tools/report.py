"""MCP报告生成工具

提供基于文档内容的结构化报告生成能力，支持研究、分析和综述三种报告类型。
"""

import asyncio
import json

from app.mcp_server.tools import mcp_tool
from app.mcp_server.server import run_with_context
from app.utils.logger import logger

VALID_REPORT_TYPES = {"research", "analysis", "summary"}
"""report_generator支持的报告类型集合

- research: 研究报告，包含背景、方法、发现和结论
- analysis: 分析报告，侧重数据分析和洞察
- summary: 综述报告，对已有内容进行归纳总结
"""


@mcp_tool(
    name="report_generator",
    description="基于文档内容生成结构化报告，支持research/analysis/summary三种类型",
    version="1.0.0",
)
async def report_generator(
    topic: str,
    content: str = "",
    report_type: str = "research",
) -> str:
    """基于文档内容生成结构化报告

    根据指定主题和参考内容，生成结构化的分析报告。
    不同报告类型侧重不同的分析维度和输出格式。

    Args:
        topic: 报告主题，如"人工智能在医疗领域的应用"
        content: 参考内容（可选），提供背景资料供报告参考
        report_type: 报告类型，可选值：
            - research: 研究报告，包含背景、方法、发现和结论（默认）
            - analysis: 分析报告，侧重数据分析和洞察
            - summary: 综述报告，对已有内容进行归纳总结

    Returns:
        JSON格式字符串，包含生成的报告内容或错误信息
    """
    try:
        if report_type not in VALID_REPORT_TYPES:
            return json.dumps(
                {
                    "success": False,
                    "result": f"不支持的报告类型: {report_type}，可选值: {', '.join(VALID_REPORT_TYPES)}",
                    "error": "invalid_type",
                },
                ensure_ascii=False,
            )

        def _generate():
            from app.tools.document_tools import ReportGeneratorTool

            tool = ReportGeneratorTool()
            return tool.execute(topic=topic, content=content, report_type=report_type)

        result = await asyncio.to_thread(run_with_context, _generate)
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        logger.error("MCP report_generator failed: %s", str(e))
        return json.dumps(
            {"success": False, "result": f"生成失败: {str(e)}", "error": str(e)},
            ensure_ascii=False,
        )
