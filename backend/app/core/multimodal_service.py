import base64
import os
from typing import Any, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger
from app.core.llm_client import LLMClient


class MultiModalService(SingletonService):
    """
    多模态服务 - 图片问答能力

    核心功能：
    1. 图片理解：识别图片中的文字、物体、场景
    2. 图片问答：基于图片内容回答问题
    3. 图片描述：生成图片的详细描述

    技术方案：
    - 使用Qwen-VL多模态大模型进行图片理解
    - 图片以base64编码传入API
    - 支持单图和多图输入

    使用场景：
    - 用户上传截图询问内容
    - 识别文档中的图表数据
    - 分析产品图片
    """

    SUPPORTED_FORMATS = frozenset({"jpg", "jpeg", "png", "gif", "bmp", "webp"})
    MAX_IMAGE_SIZE = 10 * 1024 * 1024

    def initialize(self):
        self._vl_model = os.environ.get("VL_MODEL_NAME", "qwen-vl-plus")
        logger.info("MultiModalService initialized with model: %s", self._vl_model)

    def analyze_image(
        self,
        image_data: str,
        query: str = "请描述这张图片的内容",
        image_format: str = "jpg",
    ) -> Dict[str, Any]:
        """
        分析图片并回答问题

        Args:
            image_data: base64编码的图片数据
            query: 用户关于图片的问题
            image_format: 图片格式

        Returns:
            分析结果
        """
        if not image_data:
            return {"success": False, "result": "图片数据不能为空", "error": "empty_image"}

        if image_format.lower() not in self.SUPPORTED_FORMATS:
            return {
                "success": False,
                "result": f"不支持的图片格式: {image_format}，支持: {', '.join(self.SUPPORTED_FORMATS)}",
                "error": "unsupported_format",
            }

        try:
            llm = LLMClient.get_instance()

            image_url = f"data:image/{image_format};base64,{image_data}"

            messages = [
                {
                    "role": "user",
                    "content": [
                        {"image": image_url},
                        {"text": query},
                    ],
                }
            ]

            result = llm.chat(
                messages=messages,
                model=self._vl_model,
                temperature=0.3,
                max_tokens=1000,
            )

            answer = result.get("content", "").strip()

            return {
                "success": True,
                "result": {
                    "answer": answer,
                    "query": query,
                    "model": self._vl_model,
                    "token_count": result.get("total_tokens", 0),
                },
            }

        except Exception as e:
            logger.error("Image analysis failed: %s", str(e))
            return {"success": False, "result": f"图片分析失败: {str(e)}", "error": str(e)}

    def extract_text_from_image(self, image_data: str, image_format: str = "jpg") -> Dict[str, Any]:
        """
        从图片中提取文字（OCR）

        Args:
            image_data: base64编码的图片数据
            image_format: 图片格式

        Returns:
            提取的文字内容
        """
        query = (
            "请仔细识别并提取这张图片中的所有文字内容，"
            "保持原始的排版和格式。如果图片中没有文字，请说明图片的内容。"
        )
        return self.analyze_image(image_data, query, image_format)

    def describe_image(self, image_data: str, image_format: str = "jpg") -> Dict[str, Any]:
        """
        生成图片的详细描述

        Args:
            image_data: base64编码的图片数据
            image_format: 图片格式

        Returns:
            图片描述
        """
        query = (
            "请详细描述这张图片的内容，包括：\n"
            "1. 图片中的主要物体和场景\n"
            "2. 图片中的文字内容（如有）\n"
            "3. 图片的整体风格和色调\n"
            "4. 图片可能传达的信息或含义"
        )
        return self.analyze_image(image_data, query, image_format)

    @staticmethod
    def encode_image(file_path: str) -> Optional[str]:
        """
        将图片文件编码为base64字符串

        Args:
            file_path: 图片文件路径

        Returns:
            base64编码的图片数据
        """
        try:
            with open(file_path, "rb") as f:
                return base64.b64encode(f.read()).decode("utf-8")
        except Exception as e:
            logger.error("Failed to encode image: %s", str(e))
            return None

    @staticmethod
    def get_image_format(filename: str) -> str:
        ext = os.path.splitext(filename)[1].lower().lstrip(".")
        if ext == "jpeg":
            ext = "jpg"
        return ext if ext in MultiModalService.SUPPORTED_FORMATS else "jpg"
