"""
向量存储模块

本模块管理向量索引的创建、更新和检索，支持Milvus/ChromaDB双引擎。

核心职责：
1. 向量索引的创建、更新和删除
2. 基于余弦相似度的向量检索
3. 元数据过滤和分页查询
4. 持久化存储支持
5. Milvus/ChromaDB双引擎自动切换

引擎策略：
- 优先使用Milvus（高性能分布式向量数据库，支持百万级向量）
- ChromaDB作为轻量级降级方案（无需额外部署）
- Milvus不可用时自动降级为ChromaDB

设计模式：单例模式，全局共享向量存储实例

使用示例：
    vs = VectorStore.get_instance()
    
    # 添加文档
    vs.add_documents("kb_123", [
        {"id": "doc1", "embedding": [0.1, 0.2, ...], "content": "文档内容", "metadata": {}}
    ])
    
    # 检索
    results = vs.search("kb_123", query_embedding=[0.1, 0.2, ...], top_k=5)
"""

import json
import os
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger
from app.utils.cache import LRUCache


class VectorStore(SingletonService):
    """
    向量存储 - 支持Milvus/ChromaDB双引擎的向量索引管理

    核心职责：
    1. 向量索引的创建、更新和删除
    2. 基于余弦相似度的向量检索
    3. 元数据过滤和分页查询
    4. 持久化存储支持
    5. Milvus/ChromaDB双引擎自动切换

    双引擎架构：
    ┌─────────────────────────────────────────────────────────┐
    │                      VectorStore                        │
    │  ┌─────────────────┐      ┌─────────────────────────┐  │
    │  │  MilvusAdapter  │      │   ChromaDB (fallback)   │  │
    │  │  - 高性能       │      │   - 轻量级              │  │
    │  │  - 分布式       │      │   - 嵌入式              │  │
    │  │  - 百万级向量   │      │   - 小规模场景          │  │
    │  └─────────────────┘      └─────────────────────────┘  │
    └─────────────────────────────────────────────────────────┘

    内部状态：
        _persist_dir: ChromaDB持久化目录路径
        _client: ChromaDB客户端实例
        _collections: Collection缓存（OrderedDict，支持LRU淘汰）
        _lock: 线程锁，保护并发访问
        _milvus_adapter: Milvus适配器实例
        _use_milvus: 是否使用Milvus引擎
        _embedding_dimension: 向量维度（从EmbeddingManager获取）

    设计考量：
    - 优先使用Milvus（高性能分布式向量数据库）
    - ChromaDB作为轻量级降级方案
    - 每个知识库对应一个独立的Collection
    - 支持增量添加和删除文档向量
    """

    _MAX_CACHED_COLLECTIONS = 50

    def initialize(self):
        """
        初始化向量存储

        初始化流程：
        1. 设置ChromaDB持久化目录
        2. 初始化客户端和集合缓存
        3. 检测向量维度（从EmbeddingManager获取）
        4. 尝试初始化Milvus适配器
        5. 根据Milvus可用性选择引擎

        内部状态初始化：
        - _persist_dir: ChromaDB数据存储路径，默认data/chroma_db
        - _client: ChromaDB客户端，延迟初始化
        - _collections: Collection缓存字典，使用OrderedDict支持LRU
        - _lock: 可重入锁，保护并发访问
        - _milvus_adapter: Milvus适配器实例
        - _use_milvus: 引擎选择标志
        - _embedding_dimension: 向量维度，用于创建Milvus Collection
        """
        self._persist_dir = "data/chroma_db"
        self._client = None
        self._collections: OrderedDict[str, Any] = OrderedDict()
        self._lock = threading.RLock()

        self._milvus_adapter = None
        self._use_milvus = False
        self._embedding_dimension = self._detect_embedding_dimension()
        self._init_milvus()

        logger.info(
            "VectorStore initialized (engine=%s, dimension=%d)",
            "milvus" if self._use_milvus else "chromadb",
            self._embedding_dimension,
        )

    @staticmethod
    def _detect_embedding_dimension() -> int:
        """
        从EmbeddingManager获取实际向量维度

        维度检测优先级：
        1. EmbeddingManager.dimension（最准确）
        2. Flask应用配置EMBEDDING_DIMENSION
        3. 默认值1024（BGE-M3的维度）

        Returns:
            向量维度整数
        """
        try:
            from app.core.embedding_manager import EmbeddingManager
            em = EmbeddingManager.get_instance()
            return em.dimension
        except Exception:
            try:
                from flask import current_app
                return current_app.config.get("EMBEDDING_DIMENSION", 1024)
            except RuntimeError:
                return 1024

    def _init_milvus(self) -> None:
        """
        初始化Milvus适配器，失败时降级为ChromaDB

        初始化流程：
        1. 导入MilvusAdapter
        2. 从环境变量读取连接配置
           - MILVUS_HOST: Milvus服务地址，默认localhost
           - MILVUS_PORT: Milvus服务端口，默认19530
           - MILVUS_USER: 用户名（可选）
           - MILVUS_PASSWORD: 密码（可选）
           - MILVUS_DB: 数据库名，默认default
        3. 尝试连接Milvus
        4. 连接失败则降级为ChromaDB

        降级策略：
        - Milvus连接失败时自动切换到ChromaDB
        - 不影响应用启动，只是性能降低
        """
        try:
            from app.core.milvus_store import MilvusAdapter

            self._milvus_adapter = MilvusAdapter()

            host = os.environ.get("MILVUS_HOST", "localhost")
            port = int(os.environ.get("MILVUS_PORT", "19530"))
            user = os.environ.get("MILVUS_USER", "")
            password = os.environ.get("MILVUS_PASSWORD", "")
            db_name = os.environ.get("MILVUS_DB", "default")

            if self._milvus_adapter.initialize(host, port, user, password, db_name):
                self._use_milvus = True
            else:
                self._use_milvus = False
                self._milvus_adapter = None
        except Exception as e:
            logger.warning("Milvus init failed: %s, using ChromaDB", str(e))
            self._use_milvus = False
            self._milvus_adapter = None

    def configure(self, persist_dir: str = "data/chroma_db") -> None:
        """
        配置向量存储参数

        Args:
            persist_dir: ChromaDB持久化目录路径
        """
        self._persist_dir = persist_dir

    def _get_client(self):
        """
        获取ChromaDB客户端（延迟初始化）

        延迟初始化原因：
        - 避免应用启动时因ChromaDB不可用而失败
        - 只有实际使用时才创建客户端

        Returns:
            ChromaDB客户端实例或MockChromaClient
        """
        # 如果客户端已创建，直接返回
        if self._client is not None:
            return self._client
        
        try:
            import chromadb
            # 确保持久化目录存在
            os.makedirs(self._persist_dir, exist_ok=True)
            # 创建持久化客户端
            self._client = chromadb.PersistentClient(path=self._persist_dir)
        except ImportError:
            # ChromaDB未安装，使用内存模拟客户端
            logger.warning("ChromaDB not installed, using in-memory mock")
            self._client = MockChromaClient()
        
        return self._client

    def get_or_create_collection(self, knowledge_base_id: str) -> Any:
        """
        获取或创建知识库对应的向量集合

        集合命名规则：kb_{knowledge_base_id}

        缓存策略：
        - 使用OrderedDict实现LRU缓存
        - 命中时移动到末尾（最近使用）
        - 超过上限时淘汰最久未访问的集合

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            ChromaDB Collection对象
        """
        with self._lock:
            # 检查缓存中是否已存在该集合
            if knowledge_base_id in self._collections:
                # 命中缓存，移动到末尾（标记为最近使用）
                self._collections.move_to_end(knowledge_base_id)
                return self._collections[knowledge_base_id]
            
            # 缓存未命中，从ChromaDB获取或创建集合
            client = self._get_client()
            # 创建Collection，使用余弦相似度作为距离度量
            collection = client.get_or_create_collection(
                name=f"kb_{knowledge_base_id}",
                metadata={"hnsw:space": "cosine"},  # HNSW索引使用余弦距离
            )
            
            # 将集合加入缓存
            self._collections[knowledge_base_id] = collection
            # 检查是否需要淘汰
            self._evict_if_needed()
            
            return collection

    def add_documents(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
    ) -> int:
        """
        向向量存储中添加文档

        处理流程：
        1. 检查文档列表是否为空
        2. 优先使用Milvus引擎
           - 创建Collection（如果不存在）
           - 添加文档向量
        3. Milvus失败时降级为ChromaDB
           - 获取或创建Collection
           - 准备数据（ids、embeddings、documents、metadatas）
           - 转换metadata中的非基本类型为字符串
           - 执行upsert操作

        数据格式要求：
        - id: 文档唯一标识符
        - embedding: 文档向量（维度需与Collection一致）
        - content: 文档内容文本
        - metadata: 元数据字典（值只能是str/int/float/bool）

        Args:
            knowledge_base_id: 知识库ID
            documents: 文档列表，每个包含id、embedding、content、metadata

        Returns:
            成功添加的文档数量
        """
        # 空文档列表检查
        if not documents:
            return 0

        # 优先使用Milvus引擎
        if self._use_milvus and self._milvus_adapter:
            collection_name = f"kb_{knowledge_base_id}"
            # 从第一个文档获取向量维度，用于创建Collection
            if documents and documents[0].get("embedding"):
                dim = len(documents[0]["embedding"])
                # 创建Collection（如果不存在）
                self._milvus_adapter.create_collection(collection_name, dim)
            # 添加文档到Milvus
            count = self._milvus_adapter.add_documents(collection_name, documents)
            if count > 0:
                return count
            # Milvus添加失败，记录警告并降级到ChromaDB
            logger.warning("Milvus add_documents failed, falling back to ChromaDB")

        # 降级方案：使用ChromaDB
        collection = self.get_or_create_collection(knowledge_base_id)

        # 准备ChromaDB所需的数据格式
        ids = [doc["id"] for doc in documents]  # 文档ID列表
        embeddings = [doc["embedding"] for doc in documents]  # 向量列表
        contents = [doc["content"] for doc in documents]  # 内容列表
        metadatas = [doc.get("metadata", {}) for doc in documents]  # 元数据列表

        # 转换metadata中的非基本类型为字符串
        # ChromaDB只支持str/int/float/bool类型的metadata值
        for meta in metadatas:
            for key, value in list(meta.items()):
                if not isinstance(value, (str, int, float, bool)):
                    meta[key] = str(value)

        try:
            # 执行upsert操作（插入或更新）
            collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=contents,
                metadatas=metadatas,
            )
            logger.info("Added %d documents to kb_%s", len(ids), knowledge_base_id)
            return len(ids)
        except Exception as e:
            logger.error("Failed to add documents: %s", str(e))
            return 0

    def delete_documents(self, knowledge_base_id: str, document_ids: List[str]) -> bool:
        """
        从向量存储中删除指定文档

        处理流程：
        1. 检查文档ID列表是否为空
        2. 优先使用Milvus引擎删除
        3. Milvus失败时降级为ChromaDB删除

        Args:
            knowledge_base_id: 知识库ID
            document_ids: 待删除的文档ID列表

        Returns:
            删除成功返回True，失败返回False
        """
        if not document_ids:
            return True

        if self._use_milvus and self._milvus_adapter:
            collection_name = f"kb_{knowledge_base_id}"
            if self._milvus_adapter.delete_documents(collection_name, document_ids):
                return True
            logger.warning("Milvus delete_documents failed, falling back to ChromaDB")

        try:
            collection = self.get_or_create_collection(knowledge_base_id)
            collection.delete(ids=document_ids)
            logger.info("Deleted %d documents from kb_%s", len(document_ids), knowledge_base_id)
            return True
        except Exception as e:
            logger.error("Failed to delete documents: %s", str(e))
            return False

    def search(
        self,
        knowledge_base_id: str = "",
        query_embedding: Optional[List[float]] = None,
        top_k: int = 5,
        filter_metadata: Optional[Dict] = None,
        document_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        向量检索 - 基于余弦相似度查找最相关的文档

        检索流程：
        1. 优先使用Milvus引擎检索
           - 构建过滤表达式（支持知识库ID、元数据、文档ID过滤）
           - 执行向量相似度搜索
        2. Milvus失败时降级为ChromaDB检索
           - 获取Collection
           - 转换过滤条件为ChromaDB语法
           - 执行查询
           - 转换距离为相似度分数

        Milvus过滤表达式语法：
        - 简单相等: metadata["key"] == "value"
        - IN操作: metadata["key"] in ["v1", "v2"]
        - 逻辑组合: condition1 and condition2

        ChromaDB距离转换：
        - ChromaDB返回的是距离（distance），越小越相似
        - 相似度分数 = (2 - distance) / 2，范围[0, 1]
        - 余弦距离 = 1 - 余弦相似度

        Args:
            knowledge_base_id: 知识库ID
            query_embedding: 查询文本的向量表示
            top_k: 返回最相关的K个结果
            filter_metadata: 元数据过滤条件
            document_ids: 限定检索的文档ID列表

        Returns:
            检索结果列表，每个结果包含：
            - id: 文档ID
            - content: 文档内容
            - metadata: 元数据
            - score: 相似度分数 [0, 1]
            - source: 来源标识 "vector"
        """
        # 优先使用Milvus引擎
        if self._use_milvus and self._milvus_adapter:
            collection_name = f"kb_{knowledge_base_id}"
            filter_expr = None
            conditions = []
            
            # 构建Milvus过滤表达式
            # 条件1：知识库ID过滤
            if knowledge_base_id:
                conditions.append(f'metadata["knowledge_base_id"] == "{knowledge_base_id}"')
            
            # 条件2：元数据过滤
            if filter_metadata:
                for k, v in filter_metadata.items():
                    if isinstance(v, dict) and "$in" in v:
                        # IN操作：metadata["key"] in ["v1", "v2"]
                        values = v["$in"]
                        in_parts = ", ".join(f'"{val}"' if isinstance(val, str) else str(val) for val in values)
                        conditions.append(f'metadata["{k}"] in [{in_parts}]')
                    elif isinstance(v, str):
                        # 字符串相等
                        conditions.append(f'metadata["{k}"] == "{v}"')
                    elif isinstance(v, (int, float, bool)):
                        # 数值/布尔相等
                        conditions.append(f'metadata["{k}"] == {v}')
            
            # 条件3：文档ID列表过滤
            if document_ids:
                in_parts = ", ".join(f'"{did}"' for did in document_ids)
                conditions.append(f'metadata["document_id"] in [{in_parts}]')
            
            # 组合所有条件
            if conditions:
                filter_expr = " and ".join(conditions)

            # 调用Milvus检索
            results = self._milvus_adapter.search(
                collection_name, query_embedding, top_k, filter_expr,
            )
            if results:
                # 为结果添加来源标识
                for r in results:
                    r["source"] = "vector"
                return results
            # Milvus检索失败，记录警告并降级到ChromaDB
            logger.warning("Milvus search failed, falling back to ChromaDB")

        # 降级方案：使用ChromaDB检索
        # 参数校验
        if not knowledge_base_id:
            logger.warning("Vector search skipped: knowledge_base_id is empty")
            return []

        if not query_embedding:
            logger.warning("Vector search skipped: query_embedding is None for kb_id=%s", knowledge_base_id)
            return []

        try:
            collection = self.get_or_create_collection(knowledge_base_id)
            collection_count = collection.count() if hasattr(collection, 'count') else -1
            logger.info(
                "Vector search: kb_id=%s, embedding_dim=%d, top_k=%d, collection_count=%d, use_milvus=%s",
                knowledge_base_id, len(query_embedding), top_k, collection_count, self._use_milvus,
            )
            
            # 构建ChromaDB查询参数
            kwargs = {
                "query_embeddings": [query_embedding],
                "n_results": top_k,
            }
            
            # 转换过滤条件为ChromaDB语法
            if filter_metadata:
                chroma_where = self._convert_to_chroma_where(filter_metadata)
                if chroma_where:
                    kwargs["where"] = chroma_where

            # 执行查询
            results = collection.query(**kwargs)

            # 转换ChromaDB结果为统一格式
            search_results = []
            if results and results["ids"] and results["ids"][0]:
                for i, doc_id in enumerate(results["ids"][0]):
                    score = max(0.0, (2.0 - results["distances"][0][i]) / 2.0) if results["distances"] else 0.0
                    search_results.append({
                        "id": doc_id,
                        "content": results["documents"][0][i] if results["documents"] else "",
                        "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                        "score": score,
                        "source": "vector",
                    })

            logger.info("Vector search result: kb_id=%s, found=%d results", knowledge_base_id, len(search_results))
            return search_results

        except Exception as e:
            error_msg = str(e)
            if "dimension" in error_msg.lower():
                logger.error(
                    "Vector search dimension mismatch for kb_id=%s: %s. "
                    "This usually means the embedding model has changed. "
                    "Please re-index the knowledge base documents to fix this issue.",
                    knowledge_base_id, error_msg,
                )
                return self._search_with_dimension_adaptation(
                    knowledge_base_id, query_embedding, top_k, filter_metadata, document_ids,
                )
            logger.error("Vector search failed: kb_id=%s, error=%s", knowledge_base_id, error_msg, exc_info=True)
            return []

    def _search_with_dimension_adaptation(
        self,
        knowledge_base_id: str,
        query_embedding: List[float],
        top_k: int,
        filter_metadata: Optional[Dict] = None,
        document_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        维度不匹配时的自适应检索

        当查询向量维度与集合维度不匹配时，尝试检测集合维度
        并使用正确维度重新生成查询向量进行检索。

        Args:
            knowledge_base_id: 知识库ID
            query_embedding: 原始查询向量
            top_k: 返回结果数量
            filter_metadata: 元数据过滤条件
            document_ids: 文档ID列表

        Returns:
            检索结果列表
        """
        try:
            collection_dim = self.get_collection_dimension(knowledge_base_id)
            query_dim = len(query_embedding)

            if collection_dim is None or collection_dim == 0:
                logger.warning("Cannot determine collection dimension for kb_%s, returning empty", knowledge_base_id)
                return []

            if collection_dim == query_dim:
                logger.info("Dimension match after adaptation check for kb_%s, retrying search", knowledge_base_id)
                return self._execute_chroma_search(knowledge_base_id, query_embedding, top_k, filter_metadata, document_ids)

            logger.warning(
                "Dimension mismatch for kb_%s: collection=%d vs query=%d. "
                "Documents need to be re-indexed with the current embedding model.",
                knowledge_base_id, collection_dim, query_dim,
            )
            return []
        except Exception as e:
            logger.error("Dimension adaptation failed for kb_%s: %s", knowledge_base_id, str(e))
            return []

    def get_collection_dimension(self, knowledge_base_id: str) -> Optional[int]:
        """
        获取知识库向量集合的实际维度

        通过peek方法获取集合中的一条数据来检测实际维度。

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            向量维度，如果集合为空或无法检测则返回None
        """
        try:
            collection = self.get_or_create_collection(knowledge_base_id)
            collection_count = collection.count() if hasattr(collection, 'count') else 0
            if collection_count == 0:
                return None
            peek_result = collection.peek(limit=1)
            if peek_result and peek_result.get("embeddings") and peek_result["embeddings"]:
                return len(peek_result["embeddings"][0])
            return None
        except Exception as e:
            logger.error("Failed to get collection dimension for kb_%s: %s", knowledge_base_id, str(e))
            return None

    def _execute_chroma_search(
        self,
        knowledge_base_id: str,
        query_embedding: List[float],
        top_k: int,
        filter_metadata: Optional[Dict] = None,
        document_ids: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        执行ChromaDB向量检索（内部方法）

        Args:
            knowledge_base_id: 知识库ID
            query_embedding: 查询向量
            top_k: 返回结果数量
            filter_metadata: 元数据过滤条件
            document_ids: 文档ID列表

        Returns:
            检索结果列表
        """
        collection = self.get_or_create_collection(knowledge_base_id)
        kwargs = {
            "query_embeddings": [query_embedding],
            "n_results": top_k,
        }
        if filter_metadata:
            chroma_where = self._convert_to_chroma_where(filter_metadata)
            if chroma_where:
                kwargs["where"] = chroma_where
        if document_ids:
            chroma_where = self._convert_to_chroma_where({"document_id": {"$in": document_ids}})
            if chroma_where:
                if "where" in kwargs:
                    kwargs["where"] = {"$and": [kwargs["where"], chroma_where]}
                else:
                    kwargs["where"] = chroma_where

        results = collection.query(**kwargs)
        search_results = []
        if results and results["ids"] and results["ids"][0]:
            for i, doc_id in enumerate(results["ids"][0]):
                score = max(0.0, (2.0 - results["distances"][0][i]) / 2.0) if results["distances"] else 0.0
                search_results.append({
                    "id": doc_id,
                    "content": results["documents"][0][i] if results["documents"] else "",
                    "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                    "score": score,
                    "source": "vector",
                })
        return search_results

    @staticmethod
    def _convert_to_chroma_where(filter_metadata: Dict) -> Optional[Dict]:
        """
        将内部filter_metadata格式转换为ChromaDB where语法

        格式转换示例：
        - 内部: {"document_id": "xxx"}
          ChromaDB: {"document_id": "xxx"}

        - 内部: {"document_id": {"$in": ["id1", "id2"]}}
          ChromaDB: {"$or": [{"document_id": "id1"}, {"document_id": "id2"}]}

        ChromaDB where语法限制：
        - 不支持$in操作符
        - 需要将$in转换为$or组合
        - 简单条件直接传递

        Args:
            filter_metadata: 内部格式的过滤条件

        Returns:
            ChromaDB where格式的过滤条件，或None
        """
        # 空条件检查
        if not filter_metadata:
            return None

        # 存储转换后的条件
        conditions = []
        
        # 遍历每个过滤条件
        for key, value in filter_metadata.items():
            if isinstance(value, dict) and "$in" in value:
                # $in操作符：转换为$or组合
                # 例如：{"document_id": {"$in": ["id1", "id2"]}}
                # 转换为：[{"document_id": "id1"}, {"document_id": "id2"}]
                for v in value["$in"]:
                    conditions.append({key: v})
            elif isinstance(value, (str, int, float, bool)):
                # 简单条件：直接使用
                conditions.append({key: value})

        # 没有有效条件
        if not conditions:
            return None

        # 单个条件：直接返回
        if len(conditions) == 1:
            return conditions[0]

        # 多个条件：使用$or组合
        return {"$or": conditions}

    def delete_collection(self, knowledge_base_id: str) -> bool:
        """
        删除知识库的整个向量集合（含所有文档向量）

        处理流程：
        1. 优先使用Milvus引擎删除Collection
        2. Milvus失败时降级为ChromaDB删除
        3. 清理本地Collection缓存

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            删除成功返回True，失败返回False
        """
        if self._use_milvus and self._milvus_adapter:
            collection_name = f"kb_{knowledge_base_id}"
            if self._milvus_adapter.delete_collection(collection_name):
                self._collections.pop(knowledge_base_id, None)
                return True
            logger.warning("Milvus delete_collection failed, falling back to ChromaDB")

        try:
            client = self._get_client()
            client.delete_collection(name=f"kb_{knowledge_base_id}")
            self._collections.pop(knowledge_base_id, None)
            return True
        except Exception as e:
            logger.error("Failed to delete collection: %s", str(e))
            return False

    def get_documents_by_ids(
        self,
        knowledge_base_id: str,
        doc_ids: List[str],
    ) -> List[Dict[str, Any]]:
        """
        根据文档ID列表直接获取文档内容（不进行向量检索）

        使用场景：
        - 向量检索和BM25检索均未返回结果时的兜底
        - 已知文档ID需要获取内容的场景
        - 文档预览功能

        处理流程：
        1. 检查文档ID列表是否为空
        2. 优先使用Milvus引擎获取
        3. Milvus失败时降级为ChromaDB获取

        Args:
            knowledge_base_id: 知识库ID
            doc_ids: 文档ID列表（chunk级别的ID）

        Returns:
            文档内容列表，每个包含：
            - id: 文档ID
            - content: 文档内容
            - metadata: 元数据
        """
        # 空ID列表检查
        if not doc_ids:
            return []

        # 优先使用Milvus引擎
        if self._use_milvus and self._milvus_adapter:
            try:
                collection_name = f"kb_{knowledge_base_id}"
                results = self._milvus_adapter.get_by_ids(collection_name, doc_ids)
                if results:
                    return results
            except Exception as e:
                # Milvus获取失败，记录警告并降级到ChromaDB
                logger.warning("Milvus get_by_ids failed, falling back to ChromaDB: %s", str(e))

        # 降级方案：使用ChromaDB
        try:
            collection = self.get_or_create_collection(knowledge_base_id)
            # 调用ChromaDB的get方法，根据ID列表获取文档
            results = collection.get(ids=doc_ids, include=["documents", "metadatas"])

            # 转换结果为统一格式
            doc_list = []
            if results and results["ids"]:
                for i, doc_id in enumerate(results["ids"]):
                    doc_list.append({
                        "id": doc_id,
                        "content": results["documents"][i] if results["documents"] else "",
                        "metadata": results["metadatas"][i] if results["metadatas"] else {},
                    })
            return doc_list
        except Exception as e:
            logger.error("Failed to get documents by IDs: %s", str(e))
            return []

    def get_collection_count(self, knowledge_base_id: str) -> int:
        """
        获取知识库向量集合中的文档数量

        处理流程：
        1. 优先使用Milvus引擎统计
        2. Milvus失败时降级为ChromaDB统计

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            文档数量
        """
        if self._use_milvus and self._milvus_adapter:
            collection_name = f"kb_{knowledge_base_id}"
            count = self._milvus_adapter.get_collection_count(collection_name)
            if count > 0:
                return count

        try:
            collection = self.get_or_create_collection(knowledge_base_id)
            return collection.count()
        except Exception:
            return 0

    def get_engine_info(self) -> Dict[str, Any]:
        """
        获取当前向量引擎信息

        Returns:
            引擎信息字典，包含：
            - engine: 当前使用的引擎名称
            - milvus_available: Milvus是否可用
            - milvus_host: Milvus服务地址
            - milvus_port: Milvus服务端口
        """
        return {
            "engine": "milvus" if self._use_milvus else "chromadb",
            "milvus_available": self._use_milvus,
            "milvus_host": os.environ.get("MILVUS_HOST", "localhost"),
            "milvus_port": int(os.environ.get("MILVUS_PORT", "19530")),
        }

    def _evict_if_needed(self) -> None:
        """
        当缓存集合数量超过上限时，淘汰最久未访问的集合引用

        LRU淘汰策略：
        - OrderedDict的popitem(last=False)移除最久未访问的元素
        - 限制缓存的内存占用
        - 被淘汰的集合仍可通过_get_client重新获取
        """
        while len(self._collections) > self._MAX_CACHED_COLLECTIONS:
            evicted_key, _ = self._collections.popitem(last=False)
            logger.info("Evicted ChromaDB collection ref for kb_%s (LRU)", evicted_key)

    def shutdown(self) -> None:
        """
        关闭向量存储服务，释放内存缓存

        清理内容：
        - 清空Collection缓存
        - 重置客户端引用
        """
        with self._lock:
            count = len(self._collections)
            self._collections.clear()
            self._client = None
        logger.info("VectorStore shutdown, released %d cached collections", count)


class MockChromaClient:
    """
    ChromaDB客户端的内存模拟实现

    用于ChromaDB未安装时的降级方案，
    提供基本的向量存储功能（不支持持久化）。
    """

    def get_or_create_collection(self, name, metadata=None):
        """
        获取或创建模拟集合

        Args:
            name: 集合名称
            metadata: 集合元数据（模拟实现中忽略）

        Returns:
            MockCollection实例
        """
        return MockCollection(name)

    def delete_collection(self, name):
        """
        删除模拟集合（空实现）

        Args:
            name: 集合名称
        """
        pass


class MockCollection:
    """
    ChromaDB Collection的内存模拟实现

    使用字典存储文档数据，支持基本的CRUD操作。
    查询操作返回随机结果（模拟检索）。
    """

    def __init__(self, name):
        """
        初始化模拟集合

        Args:
            name: 集合名称
        """
        self.name = name
        # 使用字典存储文档数据，key为文档ID
        self._data = {}

    def upsert(self, ids, embeddings, documents, metadatas=None):
        """
        插入或更新文档

        Args:
            ids: 文档ID列表
            embeddings: 文档向量列表
            documents: 文档内容列表
            metadatas: 元数据列表
        """
        for i, doc_id in enumerate(ids):
            # 存储文档数据
            self._data[doc_id] = {
                "id": doc_id,
                "embedding": embeddings[i] if i < len(embeddings) else [],
                "document": documents[i] if i < len(documents) else "",
                "metadata": metadatas[i] if metadatas and i < len(metadatas) else {},
            }

    def delete(self, ids):
        """
        删除文档

        Args:
            ids: 待删除的文档ID列表
        """
        for doc_id in ids:
            # 从字典中移除文档
            self._data.pop(doc_id, None)

    def query(self, query_embeddings, n_results=5, where=None):
        """
        查询文档（模拟实现，返回随机结果）

        注意：这是模拟实现，不进行真正的向量相似度计算。
        实际使用时应安装ChromaDB或使用Milvus。

        Args:
            query_embeddings: 查询向量列表
            n_results: 返回结果数量
            where: 过滤条件（模拟实现中忽略）

        Returns:
            模拟的查询结果，格式与ChromaDB一致
        """
        import random
        # 获取所有文档
        all_docs = list(self._data.values())
        
        # 空集合检查
        if not all_docs:
            return {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}

        # 随机采样n_results个文档（模拟检索）
        sampled = random.sample(all_docs, min(n_results, len(all_docs)))
        
        # 返回ChromaDB格式的结果
        return {
            "ids": [[d["id"] for d in sampled]],
            "documents": [[d["document"] for d in sampled]],
            "metadatas": [[d["metadata"] for d in sampled]],
            "distances": [[random.random() for _ in sampled]],  # 随机距离
        }

    def count(self):
        """
        获取文档数量

        Returns:
            集合中的文档数量
        """
        return len(self._data)


class VectorStoreLRUMixin:
    """
    VectorStore的LRU淘汰辅助方法

    提供Collection缓存的LRU淘汰功能，
    可被其他需要LRU缓存的类复用。
    """

    @staticmethod
    def evict_collections(collections: OrderedDict, max_size: int) -> None:
        """
        执行LRU淘汰

        淘汰策略：
        - 从OrderedDict头部移除最久未访问的元素
        - 直到集合数量不超过max_size

        Args:
            collections: 有序字典，存储集合引用
            max_size: 最大缓存数量
        """
        while len(collections) > max_size:
            evicted_key, _ = collections.popitem(last=False)
            logger.info("Evicted ChromaDB collection for kb_%s (LRU)", evicted_key)
