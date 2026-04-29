"""MCP知识库检索工具

提供知识库深度融合检索能力，支持向量检索、BM25检索和知识图谱检索三路融合，
通过RRF（Reciprocal Rank Fusion）算法合并排序结果。
"""

import asyncio
import json

from app.mcp_server.tools import mcp_tool
from app.mcp_server.server import run_with_context
from app.core.deep_fusion_retriever import DeepFusionRetriever
from app.utils.logger import logger


@mcp_tool(
    name="knowledge_search",
    description="在知识库中进行深度融合检索，支持向量+BM25+知识图谱三路检索",
    version="1.0.0",
)
async def knowledge_search(
    query: str,
    knowledge_base_id: str,
    top_k: int = 5,
    use_knowledge_graph: bool = True,
) -> str:
    """在知识库中进行深度融合检索

    检索流程：
    1. 向量检索：基于语义相似度召回候选文档
    2. BM25检索：基于关键词匹配召回候选文档
    3. 知识图谱检索（可选）：基于实体关系扩展召回
    4. RRF融合：三路结果按倒数排名融合，输出最终排序

    Args:
        query: 查询文本，支持自然语言提问
        knowledge_base_id: 目标知识库ID
        top_k: 返回最相关的K个结果，默认5，范围[1,50]
        use_knowledge_graph: 是否启用知识图谱检索，默认True

    Returns:
        JSON格式字符串，成功时包含：
        - success: True
        - result.query: 原始查询
        - result.documents: 检索结果列表
        - result.total: 结果总数
        失败时包含success=False和error信息
    """
    try:
        top_k = max(1, min(50, top_k))

        def _search():
            retriever = DeepFusionRetriever.get_instance()
            return retriever.retrieve(
                knowledge_base_id=knowledge_base_id,
                query=query,
                top_k=top_k,
                use_knowledge_graph=use_knowledge_graph,
            )

        results = await asyncio.to_thread(run_with_context, _search)
        return json.dumps(
            {
                "success": True,
                "result": {
                    "query": query,
                    "documents": results,
                    "total": len(results),
                },
            },
            ensure_ascii=False,
        )
    except Exception as e:
        logger.error("MCP knowledge_search failed: %s", str(e))
        return json.dumps(
            {"success": False, "result": f"检索失败: {str(e)}", "error": str(e)},
            ensure_ascii=False,
        )
