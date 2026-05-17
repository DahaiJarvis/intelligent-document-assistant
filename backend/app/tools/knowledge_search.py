"""
知识库检索工具模块

本模块实现Agent可调用的知识库检索工具，使用深度融合检索策略。

检索策略：
- 向量检索：语义相似性匹配
- BM25检索：关键词精确匹配
- 知识图谱检索：结构化关联信息
- GraphRAG社区检索：全局性信息

使用场景：
- Agent推理过程中需要从知识库获取相关信息
- 用户问题需要基于知识库内容回答
"""

from typing import Any, Dict, List, Optional

from app.tools.base_tool import BaseTool
from app.core.deep_fusion_retriever import DeepFusionRetriever
from app.utils.logger import logger


class KnowledgeSearchTool(BaseTool):
    """
    知识库检索工具 - 从知识库中检索相关文档

    Agent通过此工具在知识库中查找与用户问题相关的文档片段。
    使用深度融合检索（向量+BM25+知识图谱），确保检索质量。
    """

    def __init__(self, retriever: DeepFusionRetriever):
        self._retriever = retriever

    @property
    def name(self) -> str:
        return "knowledge_search"

    @property
    def description(self) -> str:
        return "从知识库中检索与查询相关的文档片段，支持语义检索和关键词检索"

    def execute(self, **kwargs) -> Dict[str, Any]:
        query = kwargs.get("query", "")
        knowledge_base_id = kwargs.get("knowledge_base_id", "")
        top_k = kwargs.get("top_k", 5)

        if not query:
            return {"success": False, "result": "查询内容不能为空", "error": "empty_query"}

        if not knowledge_base_id:
            return {"success": False, "result": "知识库ID不能为空", "error": "missing_kb_id"}

        try:
            results = self._retriever.retrieve(knowledge_base_id, query, top_k=top_k)
            return {
                "success": True,
                "result": {
                    "query": query,
                    "documents": results,
                    "total": len(results),
                },
            }
        except Exception as e:
            logger.error("Knowledge search failed: %s", str(e))
            return {"success": False, "result": f"检索失败: {str(e)}", "error": str(e)}
