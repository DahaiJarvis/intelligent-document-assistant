from typing import Any, Dict, List, Optional

from app.core.retrieval_strategies.base import RetrievalStrategy
from app.utils.logger import logger


class VectorRetrievalStrategy(RetrievalStrategy):
    """
    向量检索策略 - 基于语义相似度的向量检索

    检索流程：
    1. 读取文档元数据中的embedding模型信息（embedding_model/embedding_mode/embedding_dimension）
    2. 使用与文档入库时相同的模型生成查询embedding
    3. 如果无法使用相同模型，返回错误信息给用户
    4. 执行向量检索并返回结果
    """

    def __init__(self, vector_store=None, embedding_manager=None):
        self._vector_store = vector_store
        self._embedding_manager = embedding_manager

    def _get_stored_embedding_info(self, knowledge_base_id: str) -> Optional[Dict[str, Any]]:
        """
        从文档元数据中读取入库时记录的embedding模型信息

        通过采样第一条文档的metadata，获取embedding_model/embedding_mode/embedding_dimension字段。
        这些字段在文档入库时由EmbeddingManager.get_current_model_info()写入。

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            模型信息字典，如果无数据则返回None
        """
        try:
            collection = self._vector_store.get_or_create_collection(knowledge_base_id)
            if collection.count() == 0:
                return None

            sample = collection.peek(limit=1)
            if not sample or not sample.get('metadatas') or len(sample['metadatas']) == 0:
                return None

            metadata = sample['metadatas'][0]
            embedding_mode = metadata.get('embedding_mode')
            if not embedding_mode:
                return None

            return {
                'embedding_model': metadata.get('embedding_model', ''),
                'embedding_mode': embedding_mode,
                'embedding_dimension': metadata.get('embedding_dimension', 0),
            }
        except Exception as e:
            logger.warning("Failed to read embedding info for kb_%s: %s", knowledge_base_id, str(e))
            return None

    def _get_matched_query_embedding(
        self, query: str, knowledge_base_id: str
    ) -> tuple:
        """
        根据文档入库时的embedding模型信息，生成匹配的查询embedding

        匹配逻辑：
        1. 读取文档元数据中的embedding_mode
        2. 如果当前可以使用相同模式，则使用该模式生成查询embedding
        3. 如果无法使用相同模式，返回(None, 错误信息)

        Args:
            query: 查询文本
            knowledge_base_id: 知识库ID

        Returns:
            (embedding, None) 成功时返回embedding和None
            (None, error_msg) 失败时返回None和错误信息
        """
        stored_info = self._get_stored_embedding_info(knowledge_base_id)

        # 无历史模型信息（旧数据），使用当前默认模型
        if not stored_info:
            logger.info(
                "VectorRetrievalStrategy: no embedding info found for kb_%s, using current default model",
                knowledge_base_id,
            )
            return self._embedding_manager.get_embedding(query), None

        stored_mode = stored_info['embedding_mode']
        stored_model = stored_info['embedding_model']
        stored_dim = stored_info['embedding_dimension']

        # 检查当前是否能使用相同模式
        if self._embedding_manager.can_use_mode(stored_mode):
            current_info = self._embedding_manager.get_current_model_info()
            # 模式相同且模型名称一致，直接使用
            if current_info['embedding_mode'] == stored_mode and current_info['embedding_model'] == stored_model:
                return self._embedding_manager.get_embedding(query), None

            # 模式可用但模型不同，使用文档入库时的模式
            logger.info(
                "VectorRetrievalStrategy: using stored embedding mode=%s model=%s for kb_%s "
                "(current mode=%s model=%s)",
                stored_mode, stored_model, knowledge_base_id,
                current_info['embedding_mode'], current_info['embedding_model'],
            )
            return self._embedding_manager.get_embedding_with_mode(query, stored_mode), None

        # 无法使用相同模式，返回错误信息
        current_info = self._embedding_manager.get_current_model_info()
        error_msg = (
            f"Embedding模型不匹配：文档入库时使用 {stored_mode} 模式（{stored_model}），"
            f"当前系统无法使用该模式（当前模式：{current_info['embedding_mode']}，"
            f"模型：{current_info['embedding_model']}）。"
            f"请重新上传文档以使用当前模型生成索引，或配置 {stored_mode} 模式的embedding服务。"
        )
        logger.error(
            "VectorRetrievalStrategy: embedding mode mismatch for kb_%s. "
            "stored: mode=%s model=%s, current: mode=%s model=%s. Cannot proceed.",
            knowledge_base_id, stored_mode, stored_model,
            current_info['embedding_mode'], current_info['embedding_model'],
        )
        return None, error_msg

    def retrieve(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        **kwargs,
    ) -> List[Dict[str, Any]]:
        filter_metadata = kwargs.get("filter_metadata")

        try:
            from app.core.tracing import Span
            with Span("strategy.vector.retrieve", attributes={"kb_id": knowledge_base_id}):
                # 使用与文档入库时匹配的模型生成查询embedding
                query_embedding, error_msg = self._get_matched_query_embedding(
                    query, knowledge_base_id
                )

                if query_embedding is None:
                    # 模型不匹配且无法使用相同模式，返回带错误信息的结果
                    logger.error(
                        "VectorRetrievalStrategy: %s", error_msg,
                    )
                    return [{
                        "content": "",
                        "score": 0.0,
                        "source": "vector",
                        "metadata": {},
                        "error": error_msg,
                    }]

                results = self._vector_store.search(
                    knowledge_base_id, query_embedding, top_k,
                    filter_metadata=filter_metadata,
                )

                if results:
                    for r in results:
                        r["source"] = "vector"
                    return results

                # 无结果时检查维度是否匹配
                collection_dim = self._vector_store.get_collection_dimension(knowledge_base_id)
                if collection_dim is not None and collection_dim != len(query_embedding):
                    logger.info(
                        "VectorRetrievalStrategy: dimension mismatch collection=%d vs query=%d for kb_%s",
                        collection_dim, len(query_embedding), knowledge_base_id,
                    )

                return []
        except Exception as e:
            logger.error("Vector retrieval strategy failed: %s", str(e))
            return []

    def is_available(self) -> bool:
        return self._vector_store is not None and self._embedding_manager is not None

    @property
    def name(self) -> str:
        return "vector"

    @property
    def default_weight(self) -> float:
        return 0.4


class BM25RetrievalStrategy(RetrievalStrategy):
    """BM25检索策略 - 基于关键词匹配的稀疏检索"""

    def __init__(self, bm25_index=None):
        self._bm25_index = bm25_index

    def retrieve(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        **kwargs,
    ) -> List[Dict[str, Any]]:
        filter_metadata = kwargs.get("filter_metadata")

        try:
            from app.core.tracing import Span
            with Span("strategy.bm25.retrieve", attributes={"kb_id": knowledge_base_id}):
                results = self._bm25_index.search(knowledge_base_id, query, top_k, filter_metadata=filter_metadata)
                for r in results:
                    r["source"] = "bm25"
                return results
        except Exception as e:
            logger.error("BM25 retrieval strategy failed: %s", str(e))
            return []

    def is_available(self) -> bool:
        return self._bm25_index is not None

    @property
    def name(self) -> str:
        return "bm25"

    @property
    def default_weight(self) -> float:
        return 0.25


class KGRetrievalStrategy(RetrievalStrategy):
    """知识图谱检索策略 - 基于实体和关系的图谱检索"""

    def __init__(self, knowledge_graph=None):
        self._knowledge_graph = knowledge_graph

    def retrieve(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        **kwargs,
    ) -> List[Dict[str, Any]]:
        filter_metadata = kwargs.get("filter_metadata")

        try:
            from app.core.tracing import Span
            with Span("strategy.kg.retrieve", attributes={"kb_id": knowledge_base_id}):
                results = self._knowledge_graph.search(knowledge_base_id, query, top_k, filter_metadata=filter_metadata)
                for r in results:
                    r["source"] = "kg"
                return results
        except Exception as e:
            logger.error("KG retrieval strategy failed: %s", str(e))
            return []

    def is_available(self) -> bool:
        return self._knowledge_graph is not None

    @property
    def name(self) -> str:
        return "kg"

    @property
    def default_weight(self) -> float:
        return 0.15


class GraphRAGRetrievalStrategy(RetrievalStrategy):
    """GraphRAG社区检索策略 - 基于社区摘要的语义匹配"""

    def __init__(self, graphrag_engine=None):
        self._graphrag_engine = graphrag_engine

    def retrieve(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        **kwargs,
    ) -> List[Dict[str, Any]]:
        if not self._graphrag_engine:
            return []

        filter_metadata = kwargs.get("filter_metadata")

        try:
            from app.core.tracing import Span
            with Span("strategy.graphrag.retrieve", attributes={"kb_id": knowledge_base_id}):
                results = self._graphrag_engine.search(knowledge_base_id, query, top_k, filter_metadata=filter_metadata)
                for r in results:
                    r["source"] = "graphrag"
                return results
        except Exception as e:
            logger.error("GraphRAG retrieval strategy failed: %s", str(e))
            return []

    def is_available(self) -> bool:
        return self._graphrag_engine is not None

    @property
    def name(self) -> str:
        return "graphrag"

    @property
    def default_weight(self) -> float:
        return 0.2
