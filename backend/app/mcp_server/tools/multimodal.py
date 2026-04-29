"""MCP多模态分析工具

提供图片内容分析能力，支持基于视觉大模型的图片问答。
图片数据以base64编码传入，支持常见图片格式。
"""

import asyncio
import json

from app.mcp_server.tools import mcp_tool
from app.mcp_server.server import run_with_context
from app.core.multimodal_service import MultiModalService
from app.utils.logger import logger

VALID_IMAGE_FORMATS = {"png", "jpg", "jpeg", "gif", "webp"}
"""image_analyze支持的图片格式集合"""


@mcp_tool(
    name="image_analyze",
    description="分析图片内容，支持图片问答",
    version="1.0.0",
)
async def image_analyze(
    image_data: str,
    query: str = "请描述这张图片的内容",
    image_format: str = "png",
) -> str:
    """分析图片内容，支持图片问答

    基于视觉大模型对图片进行内容分析和问答。
    图片数据需以base64编码传入，支持png/jpg/jpeg/gif/webp格式。

    Args:
        image_data: base64编码的图片数据字符串
        query: 关于图片的问题，默认为"请描述这张图片的内容"
        image_format: 图片格式，可选值：png/jpg/jpeg/gif/webp，默认png

    Returns:
        JSON格式字符串，包含图片分析结果或错误信息
    """
    try:
        if image_format.lower() not in VALID_IMAGE_FORMATS:
            return json.dumps(
                {
                    "success": False,
                    "result": f"不支持的图片格式: {image_format}，可选值: {', '.join(sorted(VALID_IMAGE_FORMATS))}",
                    "error": "invalid_format",
                },
                ensure_ascii=False,
            )

        normalized_format = "jpeg" if image_format.lower() == "jpg" else image_format.lower()

        def _analyze():
            mm_service = MultiModalService.get_instance()
            return mm_service.analyze_image(image_data, query, normalized_format)

        result = await asyncio.to_thread(run_with_context, _analyze)
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        logger.error("MCP image_analyze failed: %s", str(e))
        return json.dumps(
            {"success": False, "result": f"分析失败: {str(e)}", "error": str(e)},
            ensure_ascii=False,
        )
