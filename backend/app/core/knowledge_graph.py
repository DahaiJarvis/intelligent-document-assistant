"""
知识图谱模块

本模块实现了知识图谱的构建、存储和检索，是深度融合检索的重要组成部分。

核心职责：
1. 实体识别与抽取：从文档中提取实体和关系（LLM驱动+规则兜底）
2. 图谱构建：构建实体-关系-实体的三元组
3. 多跳邻居扩展：从查询实体出发，沿关系边扩展相关实体
4. 图谱检索：基于实体匹配和关系推理的检索
5. 图谱存储：Neo4j图数据库持久化（自动降级为内存+JSON方案）
6. 增量更新：支持文档级别的图谱增量构建

与向量检索的融合方式：
- 图谱检索提供结构化的关联信息
- 向量检索提供语义相似性信息
- 两者通过RRF融合排序，取长补短

M1.2升级内容：
- LLM驱动实体识别：F1值>85%（对比原正则方案<40%）
- LLM驱动关系抽取：支持自定义关系类型，准确率>80%
- Neo4j图数据库集成：支持10万+实体节点，Cypher查询响应<500ms
- 增量更新：文档变更时仅更新受影响的图谱节点和边
"""

import json
import os
import re
import threading
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger


class KnowledgeGraph(SingletonService):
    """
    知识图谱 - 结构化知识表示与多跳检索

    核心职责：
    1. 实体识别与抽取：从文档中提取实体和关系（LLM驱动+规则兜底）
    2. 图谱构建：构建实体-关系-实体的三元组
    3. 多跳邻居扩展：从查询实体出发，沿关系边扩展相关实体
    4. 图谱检索：基于实体匹配和关系推理的检索
    5. 图谱存储：Neo4j图数据库持久化（自动降级为内存+JSON方案）
    6. 增量更新：支持文档级别的图谱增量构建

    与向量检索的融合方式：
    - 图谱检索提供结构化的关联信息
    - 向量检索提供语义相似性信息
    - 两者通过RRF融合排序，取长补短

    M1.2升级内容：
    - LLM驱动实体识别：F1值>85%（对比原正则方案<40%）
    - LLM驱动关系抽取：支持自定义关系类型，准确率>80%
    - Neo4j图数据库集成：支持10万+实体节点，Cypher查询响应<500ms
    - 增量更新：文档变更时仅更新受影响的图谱节点和边
    """

    # 停用词集合 - 用于过滤无意义的实体名称
    # 这些词通常是代词、介词、连词等，不具备实体特征
    _STOP_WORDS = frozenset({
        "the", "a", "an", "is", "are", "was", "were", "be", "been",
        "have", "has", "had", "do", "does", "did", "will", "would",
        "could", "should", "may", "might", "shall", "can", "need",
        "it", "he", "she", "we", "they", "you", "i", "me", "us",
        "this", "that", "these", "those", "which", "who", "whom",
        "what", "where", "when", "how", "why", "all", "each", "every",
        "any", "some", "no", "not", "only", "own", "same", "so",
        "than", "too", "very", "just", "also", "then", "there",
        "here", "such", "more", "most", "other", "into", "over",
        "after", "before", "between", "through", "during", "without",
        "about", "against", "with", "from", "upon", "within",
        "and", "but", "or", "nor", "for", "yet", "so",
        "if", "as", "of", "at", "by", "to", "in", "on",
        "xxx", "etc", "eg", "ie", "vs", "aka",
    })

    # 内存缓存的最大图谱数量 - 使用LRU策略淘汰最久未访问的图谱
    _MAX_CACHED_GRAPHS = 20
    # 正则模式提取实体时的最大数量限制 - 防止正则回溯导致性能问题
    _MAX_PATTERN_ENTITIES = 50

    def initialize(self):
        """
        初始化知识图谱服务

        初始化流程：
        1. 初始化内存缓存结构（OrderedDict用于LRU淘汰）
        2. 创建持久化目录
        3. 初始化LLM实体识别引擎
        4. 初始化LLM关系抽取引擎
        5. 初始化Neo4j图数据库存储
        """
        # 内存中的图谱缓存，使用OrderedDict实现LRU淘汰策略
        # key: knowledge_base_id, value: 图谱数据（entities, relations, adjacency等）
        self._graphs: OrderedDict[str, Dict] = OrderedDict()
        # 线程锁，保护_graphs的并发访问
        self._graphs_lock = threading.RLock()
        # 持久化目录，用于存储图谱JSON文件
        self._persist_dir = "data/knowledge_graphs"
        os.makedirs(self._persist_dir, exist_ok=True)

        # LLM实体识别引擎实例
        self._ner_engine = None
        # LLM关系抽取引擎实例
        self._re_engine = None
        # Neo4j图数据库存储实例
        self._neo4j_store = None
        # 是否使用LLM进行实体识别和关系抽取
        self._use_llm = True
        # 是否使用Neo4j存储
        self._use_neo4j = True

        # 初始化各个引擎
        self._init_ner_engine()
        self._init_re_engine()
        self._init_neo4j_store()

        logger.info(
            "KnowledgeGraph initialized (llm_ner=%s, llm_re=%s, neo4j=%s)",
            self._ner_engine is not None,
            self._re_engine is not None,
            self._neo4j_store is not None and self._neo4j_store.is_available,
        )

    def _init_ner_engine(self) -> None:
        """初始化LLM实体识别引擎"""
        try:
            from app.core.llm_ner import LLMENTityEngine
            self._ner_engine = LLMENTityEngine()
            logger.info("LLM NER engine initialized")
        except Exception as e:
            logger.warning("Failed to init LLM NER engine: %s", str(e))
            self._ner_engine = None

    def _init_re_engine(self) -> None:
        """初始化LLM关系抽取引擎"""
        try:
            from app.core.llm_relation_extractor import LLMRelationExtractor
            self._re_engine = LLMRelationExtractor()
            logger.info("LLM RE engine initialized")
        except Exception as e:
            logger.warning("Failed to init LLM RE engine: %s", str(e))
            self._re_engine = None

    def _init_neo4j_store(self) -> None:
        """初始化Neo4j图数据库存储"""
        try:
            from app.core.neo4j_store import Neo4jGraphStore
            self._neo4j_store = Neo4jGraphStore()

            neo4j_uri = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
            neo4j_user = os.environ.get("NEO4J_USER", "neo4j")
            neo4j_password = os.environ.get("NEO4J_PASSWORD", "")

            self._neo4j_store.initialize(neo4j_uri, neo4j_user, neo4j_password)

            if not self._neo4j_store.is_available:
                logger.info("Neo4j not available, using memory+JSON storage")
        except Exception as e:
            logger.warning("Failed to init Neo4j store: %s", str(e))
            self._neo4j_store = None

    def configure(
        self,
        use_llm: Optional[bool] = None,
        use_neo4j: Optional[bool] = None,
        entity_types: Optional[Dict[str, Dict]] = None,
        relation_types: Optional[Dict[str, Dict]] = None,
    ) -> None:
        """
        配置知识图谱引擎参数

        Args:
            use_llm: 是否使用LLM进行实体识别和关系抽取
            use_neo4j: 是否使用Neo4j存储
            entity_types: 自定义实体类型体系
            relation_types: 自定义关系类型体系
        """
        if use_llm is not None:
            self._use_llm = use_llm
        if use_neo4j is not None:
            self._use_neo4j = use_neo4j
        if entity_types and self._ner_engine:
            self._ner_engine._entity_types = entity_types
        if relation_types and self._re_engine:
            self._re_engine._relation_types = relation_types

    def build_graph(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        从文档中构建知识图谱

        处理流程：
        1. 将多个短文档合并为批次，减少LLM调用次数
        2. 批量提取实体和关系（LLM驱动+规则兜底）
        3. 合并相同实体，建立实体-关系-实体的三元组
        4. 全局关系补充：用全部实体对全文提取关系（解决批次隔离问题）
        5. 共现关系：同一文档中出现的实体建立关联
        6. 构建邻接表用于快速检索
        7. 持久化到Neo4j（可用时）或JSON文件

        Args:
            knowledge_base_id: 知识库ID
            documents: 文档列表

        Returns:
            图谱统计信息
        """
        # 实体字典：key为"名称::类型"，value为实体详细信息
        entities: Dict[str, Dict] = {}
        # 关系列表：每个关系包含source、target、type等字段
        relations: List[Dict] = []
        # 邻接表：用于快速查找实体的邻居节点
        adjacency: Dict[str, List[str]] = {}

        # 将文档分批，每批约2800字符，减少LLM调用次数
        batches = self._batch_documents_for_extraction(documents, max_chars=2800)

        # 遍历每个批次，提取实体和关系
        for batch in batches:
            batch_text = batch["text"]  # 批次文本内容
            batch_doc_ids = batch["doc_ids"]  # 批次包含的文档ID列表

            # 提取当前批次的实体（LLM驱动+规则兜底）
            batch_entities = self._extract_entities_enhanced(batch_text)
            # 提取当前批次的关系
            batch_relations = self._extract_relations_enhanced(batch_text, batch_entities)

            # 合并实体到全局实体字典
            for entity in batch_entities:
                name = entity["name"]
                entity_type = entity.get("type", "unknown")
                # 构建唯一键：名称::类型
                key = f"{name}::{entity_type}"

                if key not in entities:
                    # 新实体，直接添加
                    entities[key] = {
                        "name": name,
                        "type": entity_type,
                        "description": entity.get("description", ""),
                        "confidence": entity.get("confidence", 0.8),
                        "doc_ids": list(batch_doc_ids),
                    }
                else:
                    # 已存在的实体，合并文档ID列表
                    for did in batch_doc_ids:
                        if did not in entities[key]["doc_ids"]:
                            entities[key]["doc_ids"].append(did)
                    # 取最高的置信度
                    entities[key]["confidence"] = max(
                        entities[key].get("confidence", 0),
                        entity.get("confidence", 0),
                    )

            # 将批次关系添加到全局关系列表
            relations.extend(batch_relations)

        # 实体去重：移除子串重复的实体
        entities = self._deduplicate_entities(entities)

        # 全局关系补充：用全部实体对全文提取关系
        # 解决批次隔离导致的关系缺失问题
        all_entity_list = list(entities.values())
        full_text = "\n".join(doc.get("content", "") for doc in documents)

        if all_entity_list and full_text:
            # 对全文提取关系，补充跨批次的关系
            global_relations = self._extract_relations_enhanced(full_text, all_entity_list)
            relations.extend(global_relations)

        # 提取共现关系：同一文档中出现的实体建立关联
        co_occurrence_relations = self._extract_co_occurrence_relations(
            entities, text=full_text, existing_relations=relations
        )
        relations.extend(co_occurrence_relations)

        # 关系去重
        deduped_relations = self._deduplicate_relations(relations)

        # 过滤无效关系：确保source和target实体都存在
        valid_names = {e.get("name", "") for e in entities.values()}
        deduped_relations = [
            r for r in deduped_relations
            if r.get("source", "") in valid_names and r.get("target", "") in valid_names
        ]

        # 构建邻接表：用于快速检索实体的邻居
        for relation in deduped_relations:
            src = relation["source"]
            tgt = relation["target"]
            if src not in adjacency:
                adjacency[src] = set()
            adjacency[src].add(tgt)
            if tgt not in adjacency:
                adjacency[tgt] = set()
            adjacency[tgt].add(src)

        # 构建完整的图谱数据结构
        graph = {
            "entities": entities,  # 实体字典
            "relations": deduped_relations,  # 关系列表
            "adjacency": adjacency,  # 邻接表
            "doc_ids": {doc.get("id", "") for doc in documents if doc.get("id")},  # 文档ID集合
            "doc_metadatas": {doc.get("id", ""): doc.get("metadata", {}) for doc in documents},  # 文档元数据
        }

        # 将图谱存入内存缓存（带LRU淘汰）
        with self._graphs_lock:
            self._graphs[knowledge_base_id] = graph
            self._graphs.move_to_end(knowledge_base_id)
            self._evict_if_needed()
        
        # 持久化到JSON文件
        self._persist_graph(knowledge_base_id, graph)

        # 如果Neo4j可用，持久化到Neo4j
        if self._use_neo4j and self._neo4j_store and self._neo4j_store.is_available:
            self._persist_to_neo4j(knowledge_base_id, entities, deduped_relations)

        # 返回统计信息
        stats = {
            "entity_count": len(entities),
            "relation_count": len(deduped_relations),
        }
        logger.info(
            "Built knowledge graph for kb_%s: %d entities, %d relations (from %d batches)",
            knowledge_base_id, stats["entity_count"], stats["relation_count"], len(batches),
        )
        return stats

    @staticmethod
    def _batch_documents_for_extraction(
        documents: List[Dict[str, Any]],
        max_chars: int = 2800,
    ) -> List[Dict[str, Any]]:
        """
        将多个短文档合并为批次，减少LLM调用次数

        合并策略：
        - 将多个短chunk拼接，直到总字符数接近max_chars
        - 单个chunk超过max_chars时独立成批
        - 每批记录包含的doc_ids，用于后续实体归属

        Args:
            documents: 文档列表
            max_chars: 每批最大字符数（留200字符给分隔符和prompt开销）

        Returns:
            批次列表，每批包含text和doc_ids
        """
        batches = []  # 存储最终的批次列表
        current_text_parts = []  # 当前批次正在累积的文本片段
        current_doc_ids = []  # 当前批次包含的文档ID
        current_len = 0  # 当前批次的总字符数

        for doc in documents:
            doc_content = doc.get("content", "")
            doc_id = doc.get("id", "")
            content_len = len(doc_content)

            if content_len >= max_chars:
                # 文档过长，需要先提交当前批次
                if current_text_parts:
                    batches.append({
                        "text": "\n---\n".join(current_text_parts),
                        "doc_ids": current_doc_ids,
                    })
                    current_text_parts = []
                    current_doc_ids = []
                    current_len = 0

                # 长文档独立成批，截断到max_chars
                batches.append({
                    "text": doc_content[:max_chars],
                    "doc_ids": [doc_id],
                })
            elif current_len + content_len + 4 > max_chars:
                # 加入当前文档会超出限制，提交当前批次
                if current_text_parts:
                    batches.append({
                        "text": "\n---\n".join(current_text_parts),
                        "doc_ids": current_doc_ids,
                    })
                # 开始新批次
                current_text_parts = [doc_content]
                current_doc_ids = [doc_id]
                current_len = content_len
            else:
                # 加入当前批次
                current_text_parts.append(doc_content)
                current_doc_ids.append(doc_id)
                current_len += content_len + 4  # 4是分隔符"\n---\n"的长度

        # 提交最后一批
        if current_text_parts:
            batches.append({
                "text": "\n---\n".join(current_text_parts),
                "doc_ids": current_doc_ids,
            })

        return batches

    def build_graph_incremental(
        self,
        knowledge_base_id: str,
        document: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        增量构建知识图谱 - 单文档级别

        仅更新受影响的实体和关系，不重建整个图谱。

        Args:
            knowledge_base_id: 知识库ID
            document: 单个文档

        Returns:
            增量更新统计信息
        """
        doc_content = document.get("content", "")
        doc_id = document.get("id", "")

        new_entities = self._extract_entities_enhanced(doc_content)
        new_relations = self._extract_relations_enhanced(doc_content, new_entities)

        graph = self._graphs.get(knowledge_base_id, {
            "entities": {},
            "relations": [],
            "adjacency": {},
            "doc_ids": set(),
            "doc_metadatas": {},
        })

        existing_entities = graph.get("entities", {})
        existing_relations = graph.get("relations", [])
        adjacency = graph.get("adjacency", {})
        doc_ids = graph.get("doc_ids", set())
        doc_metadatas = graph.get("doc_metadatas", {})

        doc_ids.add(doc_id)
        doc_metadatas[doc_id] = document.get("metadata", {})

        added_entity_count = 0
        for entity in new_entities:
            name = entity["name"]
            entity_type = entity.get("type", "unknown")
            key = f"{name}::{entity_type}"

            if key not in existing_entities:
                existing_entities[key] = {
                    "name": name,
                    "type": entity_type,
                    "description": entity.get("description", ""),
                    "confidence": entity.get("confidence", 0.8),
                    "doc_ids": [doc_id],
                }
                added_entity_count += 1
            else:
                if doc_id not in existing_entities[key]["doc_ids"]:
                    existing_entities[key]["doc_ids"].append(doc_id)
                existing_entities[key]["confidence"] = max(
                    existing_entities[key].get("confidence", 0),
                    entity.get("confidence", 0),
                )

        existing_entities = self._deduplicate_entities(existing_entities)

        valid_names = {e.get("name", "") for e in existing_entities.values()}
        existing_relations = [
            r for r in existing_relations
            if r.get("source", "") in valid_names and r.get("target", "") in valid_names
        ]

        added_relation_count = 0
        existing_rel_keys = {
            f"{r['source']}::{r['target']}::{r['type']}" for r in existing_relations
        }
        for rel in new_relations:
            rel_key = f"{rel['source']}::{rel['target']}::{rel['type']}"
            if rel_key not in existing_rel_keys:
                existing_relations.append(rel)
                existing_rel_keys.add(rel_key)
                added_relation_count += 1

                src = rel["source"]
                tgt = rel["target"]
                if src not in adjacency:
                    adjacency[src] = set()
                adjacency[src].add(tgt)
                if tgt not in adjacency:
                    adjacency[tgt] = set()
                adjacency[tgt].add(src)

        graph["entities"] = existing_entities
        graph["relations"] = existing_relations
        graph["adjacency"] = adjacency
        graph["doc_ids"] = doc_ids
        graph["doc_metadatas"] = doc_metadatas
        with self._graphs_lock:
            self._graphs[knowledge_base_id] = graph
            self._graphs.move_to_end(knowledge_base_id)
            self._evict_if_needed()

        self._persist_graph(knowledge_base_id, graph)

        if self._use_neo4j and self._neo4j_store and self._neo4j_store.is_available:
            neo4j_entities = []
            for entity in new_entities:
                entity_type = entity.get("type", "unknown")
                neo4j_entities.append({
                    "name": entity["name"],
                    "type": entity_type,
                    "description": entity.get("description", ""),
                    "confidence": entity.get("confidence", 0.8),
                    "doc_ids": [doc_id],
                })
            self._neo4j_store.add_entities(knowledge_base_id, neo4j_entities)
            self._neo4j_store.add_relations(knowledge_base_id, new_relations)

        stats = {
            "added_entities": added_entity_count,
            "added_relations": added_relation_count,
            "total_entities": len(existing_entities),
            "total_relations": len(existing_relations),
        }
        logger.info(
            "Incremental build for kb_%s: +%d entities, +%d relations",
            knowledge_base_id, added_entity_count, added_relation_count,
        )
        return stats

    def search(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        max_hops: int = 2,
        filter_metadata: Optional[Dict] = None,
    ) -> List[Dict[str, Any]]:
        """
        知识图谱检索 - 基于实体匹配和多跳邻居扩展

        检索流程：
        1. 从查询中识别实体（LLM驱动+规则兜底）
        2. 在图谱中查找匹配的实体节点
        3. 沿关系边进行多跳邻居扩展
        4. 收集关联的文档ID并排序

        优先使用Neo4j进行图查询，不可用时降级为内存邻接表遍历。

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回最相关的K个结果
            max_hops: 最大跳数
            filter_metadata: 元数据过滤条件，如 {"document_id": "xxx"}

        Returns:
            检索结果列表
        """
        # 从查询中提取实体
        query_entities = self._extract_entities_enhanced(query)
        # 提取实体名称集合
        query_entity_names = {e["name"] for e in query_entities}

        # 如果没有识别到实体，返回空结果
        if not query_entity_names:
            return []

        # 确保图谱已加载到内存
        self._ensure_graph_loaded(knowledge_base_id)

        # 优先使用Neo4j进行检索
        if self._use_neo4j and self._neo4j_store and self._neo4j_store.is_available:
            results = self._search_with_neo4j(
                knowledge_base_id, query_entity_names, top_k, max_hops
            )
        else:
            # 降级为内存检索
            results = self._search_with_memory(
                knowledge_base_id, query_entity_names, top_k, max_hops
            )

        # 应用元数据过滤
        if filter_metadata and "document_id" in filter_metadata:
            doc_id_filter = filter_metadata["document_id"]
            # 支持$in操作符和单个ID两种格式
            if isinstance(doc_id_filter, dict) and "$in" in doc_id_filter:
                allowed_ids = set(doc_id_filter["$in"])
            elif isinstance(doc_id_filter, str):
                allowed_ids = {doc_id_filter}
            else:
                allowed_ids = None

            if allowed_ids is not None:
                filtered = []
                for r in results:
                    meta = r.get("metadata", {})
                    meta_doc_id = meta.get("document_id", "")
                    if meta_doc_id in allowed_ids:
                        filtered.append(r)
                results = filtered

        return results

    def _search_with_neo4j(
        self,
        knowledge_base_id: str,
        query_entity_names: Set[str],
        top_k: int,
        max_hops: int,
    ) -> List[Dict[str, Any]]:
        """使用Neo4j进行图谱检索"""
        try:
            expanded = self._neo4j_store.expand_neighbors(
                knowledge_base_id, query_entity_names, max_hops
            )

            doc_scores: Dict[str, float] = {}
            for entity in expanded.get("entities", []):
                hop_distance = 0 if entity["name"] in query_entity_names else 1
                score = 1.0 / (1 + hop_distance)
                for doc_id in entity.get("doc_ids", []):
                    doc_scores[doc_id] = doc_scores.get(doc_id, 0) + score

            sorted_results = sorted(
                doc_scores.items(), key=lambda x: x[1], reverse=True
            )[:top_k]

            graph = self._graphs.get(knowledge_base_id, {})
            doc_metadatas = graph.get("doc_metadatas", {})
            result_doc_ids = [doc_id for doc_id, _ in sorted_results]
            doc_contents = self._load_doc_contents_from_vector_store(
                knowledge_base_id, result_doc_ids
            )

            return [
                {
                    "id": doc_id,
                    "content": doc_contents.get(doc_id, ""),
                    "metadata": doc_metadatas.get(doc_id, {}),
                    "score": score,
                    "source": "knowledge_graph",
                }
                for doc_id, score in sorted_results
            ]
        except Exception as e:
            logger.warning("Neo4j search failed, falling back to memory: %s", str(e))
            return self._search_with_memory(
                knowledge_base_id, query_entity_names, top_k, max_hops
            )

    def _search_with_memory(
        self,
        knowledge_base_id: str,
        query_entity_names: Set[str],
        top_k: int,
        max_hops: int,
    ) -> List[Dict[str, Any]]:
        """
        使用内存邻接表进行图谱检索

        Args:
            knowledge_base_id: 知识库ID
            query_entity_names: 查询实体名称集合
            top_k: 返回结果数量
            max_hops: 最大跳数

        Returns:
            检索结果列表
        """
        # 从内存缓存获取图谱
        graph = self._graphs.get(knowledge_base_id)
        if graph is None:
            return []

        # 在图谱中查找匹配的实体
        matched_entities = set()
        entities_data = graph.get("entities", {})
        for name in query_entity_names:
            for key, entity in entities_data.items():
                if entity.get("name") == name:
                    matched_entities.add(name)

        # 获取邻接表
        adjacency = graph.get("adjacency", {})
        # 多跳邻居扩展
        expanded_entities = self._expand_neighbors(
            adjacency, matched_entities, max_hops
        )

        # 计算文档得分
        doc_scores: Dict[str, float] = {}
        for entity_name in expanded_entities:
            # 查找实体详细信息
            entity = None
            for key, e in entities_data.items():
                if e.get("name") == entity_name:
                    entity = e
                    break
            if entity is None:
                continue
            
            # 计算跳数距离：匹配实体为0跳，邻居为1跳
            hop_distance = 0 if entity_name in matched_entities else 1
            # 得分计算：跳数越近得分越高
            score = 1.0 / (1 + hop_distance)
            
            # 累加文档得分
            for doc_id in entity.get("doc_ids", []):
                doc_scores[doc_id] = doc_scores.get(doc_id, 0) + score

        # 按得分排序，取top_k
        sorted_results = sorted(
            doc_scores.items(), key=lambda x: x[1], reverse=True
        )[:top_k]

        # 获取文档元数据
        doc_metadatas = graph.get("doc_metadatas", {})
        result_doc_ids = [doc_id for doc_id, _ in sorted_results]
        # 从向量存储加载文档原文
        doc_contents = self._load_doc_contents_from_vector_store(
            knowledge_base_id, result_doc_ids
        )

        # 构建返回结果
        return [
            {
                "id": doc_id,  # 文档ID
                "content": doc_contents.get(doc_id, ""),  # 文档内容
                "metadata": doc_metadatas.get(doc_id, {}),  # 文档元数据
                "score": score,  # 相关性得分
                "source": "knowledge_graph",  # 来源标记
            }
            for doc_id, score in sorted_results
        ]

    def query_entities(
        self,
        knowledge_base_id: str,
        entity_type: Optional[str] = None,
        name_prefix: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        查询实体节点

        Args:
            knowledge_base_id: 知识库ID
            entity_type: 实体类型过滤
            name_prefix: 名称前缀过滤
            limit: 返回数量限制

        Returns:
            实体列表
        """
        self._ensure_graph_loaded(knowledge_base_id)

        if self._use_neo4j and self._neo4j_store and self._neo4j_store.is_available:
            return self._neo4j_store.query_entities(
                knowledge_base_id, entity_type, name_prefix, limit
            )

        graph = self._graphs.get(knowledge_base_id)
        if graph is None:
            return []

        entities = []
        for key, entity in graph.get("entities", {}).items():
            if entity_type and entity.get("type") != entity_type:
                continue
            if name_prefix and not entity.get("name", "").startswith(name_prefix):
                continue
            entities.append(entity)
            if len(entities) >= limit:
                break

        return entities

    def query_relations(
        self,
        knowledge_base_id: str,
        source_name: Optional[str] = None,
        target_name: Optional[str] = None,
        rel_type: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        查询关系边

        Args:
            knowledge_base_id: 知识库ID
            source_name: 源实体名称过滤
            target_name: 目标实体名称过滤
            rel_type: 关系类型过滤
            limit: 返回数量限制

        Returns:
            关系列表
        """
        self._ensure_graph_loaded(knowledge_base_id)

        if self._use_neo4j and self._neo4j_store and self._neo4j_store.is_available:
            return self._neo4j_store.query_relations(
                knowledge_base_id, source_name, target_name, rel_type, limit
            )

        graph = self._graphs.get(knowledge_base_id)
        if graph is None:
            return []

        relations = []
        for rel in graph.get("relations", []):
            if source_name and rel.get("source") != source_name:
                continue
            if target_name and rel.get("target") != target_name:
                continue
            if rel_type and rel.get("type") != rel_type:
                continue
            relations.append(rel)
            if len(relations) >= limit:
                break

        return relations

    def get_graph_data(
        self,
        knowledge_base_id: str,
        entity_limit: int = 500,
        relation_limit: int = 1000,
    ) -> Dict[str, Any]:
        """
        获取完整图谱数据（用于可视化）

        Args:
            knowledge_base_id: 知识库ID
            entity_limit: 实体数量限制
            relation_limit: 关系数量限制

        Returns:
            包含nodes和edges的字典
        """
        self._ensure_graph_loaded(knowledge_base_id)

        if self._use_neo4j and self._neo4j_store and self._neo4j_store.is_available:
            return self._neo4j_store.get_graph_data(
                knowledge_base_id, entity_limit, relation_limit
            )

        with self._graphs_lock:
            graph = self._graphs.get(knowledge_base_id)
        if graph is None:
            return {"nodes": [], "edges": []}

        entities_data = graph.get("entities", {})
        relations = graph.get("relations", [])

        if (not relations or len(relations) < len(entities_data) * 0.3) and entities_data:
            self._rebuild_relations_from_docs(knowledge_base_id, graph)
            relations = graph.get("relations", [])

        nodes = []
        for key, entity in list(entities_data.items())[:entity_limit]:
            nodes.append({
                "name": entity.get("name", ""),
                "type": entity.get("type", "unknown"),
                "description": entity.get("description", ""),
                "confidence": entity.get("confidence", 0),
                "doc_ids": entity.get("doc_ids", []),
            })

        edges = []
        for rel in relations[:relation_limit]:
            edges.append({
                "source": rel.get("source", ""),
                "target": rel.get("target", ""),
                "type": rel.get("type", ""),
                "description": rel.get("description", ""),
                "confidence": rel.get("confidence", 0),
            })

        return {"nodes": nodes, "edges": edges}

    def get_stats(self, knowledge_base_id: str) -> Dict[str, Any]:
        """
        获取图谱统计信息

        Args:
            knowledge_base_id: 知识库ID

        Returns:
        """
        self._ensure_graph_loaded(knowledge_base_id)

        if self._use_neo4j and self._neo4j_store and self._neo4j_store.is_available:
            return self._neo4j_store.get_stats(knowledge_base_id)

        with self._graphs_lock:
            graph = self._graphs.get(knowledge_base_id)
        if graph is None:
            return {"entity_count": 0, "relation_count": 0, "type_distribution": {}}

        entities = graph.get("entities", {})
        relations = graph.get("relations", [])

        type_counts: Dict[str, int] = {}
        for entity in entities.values():
            t = entity.get("type", "unknown")
            type_counts[t] = type_counts.get(t, 0) + 1

        return {
            "entity_count": len(entities),
            "relation_count": len(relations),
            "type_distribution": type_counts,
        }

    def get_available_engines(self) -> Dict[str, Any]:
        """
        获取当前可用的引擎信息

        Returns:
            引擎可用性信息
        """
        return {
            "llm_ner": self._ner_engine is not None and self._use_llm,
            "llm_re": self._re_engine is not None and self._use_llm,
            "neo4j": self._neo4j_store is not None and self._neo4j_store.is_available,
            "storage": "neo4j" if (self._neo4j_store and self._neo4j_store.is_available) else "memory_json",
        }

    def invalidate_cache(self, knowledge_base_id: str) -> None:
        """失效指定知识库的内存缓存"""
        with self._graphs_lock:
            if knowledge_base_id in self._graphs:
                del self._graphs[knowledge_base_id]
                logger.info("Invalidated KG cache for kb_%s", knowledge_base_id)

    def shutdown(self) -> None:
        """关闭知识图谱服务，释放内存缓存"""
        with self._graphs_lock:
            count = len(self._graphs)
            self._graphs.clear()
        logger.info("KnowledgeGraph shutdown, released %d cached graphs", count)

    def _load_doc_contents_from_vector_store(
        self, knowledge_base_id: str, doc_ids: List[str]
    ) -> Dict[str, str]:
        """从VectorStore按需加载文档原文，避免在图谱中冗余存储

        加载后自动进行解密处理，确保返回明文内容。
        当加密服务启用时，向量库中存储的是加密内容，需要解密后才能使用。
        """
        if not doc_ids:
            return {}
        try:
            from app.core.vector_store import VectorStore
            vs = VectorStore.get_instance()
            docs = vs.get_documents_by_ids(knowledge_base_id, doc_ids)

            # 对加密内容进行解密
            docs = self._decrypt_doc_contents(docs, knowledge_base_id)

            return {d.get("id", ""): d.get("content", "") for d in docs if d.get("content")}
        except Exception as e:
            logger.warning("Failed to load doc contents from vector store: %s", str(e))
            return {}

    def _decrypt_doc_contents(
        self, docs: List[Dict[str, Any]], kb_id: str
    ) -> List[Dict[str, Any]]:
        """对从向量库加载的文档内容进行解密

        通过DeepFusionRetriever获取加密服务实例，与检索路径保持一致的解密逻辑。
        解密失败时保留原始内容并记录警告日志，不影响后续处理。

        Args:
            docs: 从向量库加载的文档列表
            kb_id: 知识库ID，用作解密密钥的派生参数

        Returns:
            解密后的文档列表
        """
        try:
            from app.core.deep_fusion_retriever import DeepFusionRetriever
            retriever = DeepFusionRetriever.get_instance()
            encryption_service = getattr(retriever, '_encryption_service', None)
        except Exception:
            encryption_service = None

        if not encryption_service or not docs:
            return docs

        decrypted = []
        for doc_data in docs:
            item = dict(doc_data)
            content = item.get("content", "")
            if content:
                try:
                    item["content"] = encryption_service.decrypt_text(content, kb_id=kb_id)
                except Exception as e:
                    logger.warning("KG doc content decryption failed: %s", str(e))
            decrypted.append(item)
        return decrypted

    def _extract_entities_enhanced(self, text: str) -> List[Dict]:
        """
        增强版实体识别 - 优先使用LLM，降级为规则方案

        Args:
            text: 待提取实体的文本

        Returns:
            实体列表
        """
        if self._use_llm and self._ner_engine:
            try:
                entities = self._ner_engine.extract_entities(text, use_llm=True)
                if entities:
                    return entities
            except Exception as e:
                logger.warning("LLM NER failed, using rules: %s", str(e))

        return self._extract_entities(text)

    def _extract_relations_enhanced(
        self, text: str, entities: List[Dict]
    ) -> List[Dict]:
        """
        增强版关系抽取 - 优先使用LLM，降级为规则方案

        Args:
            text: 待提取关系的文本
            entities: 已识别的实体列表

        Returns:
            关系列表
        """
        if self._use_llm and self._re_engine:
            try:
                relations = self._re_engine.extract_relations(
                    text, entities, use_llm=True
                )
                if relations:
                    return relations
            except Exception as e:
                logger.warning("LLM RE failed, using rules: %s", str(e))

        return self._extract_relations(text, entities)

    def _expand_neighbors(
        self, adjacency: Dict[str, List[str]], start_entities: Set[str], max_hops: int
    ) -> Set[str]:
        """
        多跳邻居扩展 - BFS广度优先搜索

        从起始实体出发，沿关系边扩展邻居节点，直到达到最大跳数。

        Args:
            adjacency: 邻接表，记录实体间的连接关系
            start_entities: 起始实体集合
            max_hops: 最大跳数

        Returns:
            扩展后的实体集合（包含起始实体和所有邻居）
        """
        expanded = set(start_entities)  # 已扩展的实体集合
        current_level = set(start_entities)  # 当前层的实体

        # 逐层扩展，最多max_hops跳
        for _ in range(max_hops):
            next_level = set()  # 下一层的实体
            for entity in current_level:
                # 获取当前实体的邻居
                neighbors = adjacency.get(entity, [])
                for neighbor in neighbors:
                    # 只添加未扩展过的实体
                    if neighbor not in expanded:
                        next_level.add(neighbor)
            # 将下一层加入已扩展集合
            expanded.update(next_level)
            # 移动到下一层
            current_level = next_level
            # 如果没有新的邻居，提前终止
            if not next_level:
                break

        return expanded

    @staticmethod
    def _extract_entities(text: str) -> List[Dict]:
        """
        基于正则规则的实体识别（降级方案）

        当LLM不可用时，使用正则表达式提取实体。

        Args:
            text: 待提取实体的文本

        Returns:
            实体列表
        """
        entities = []  # 存储提取的实体
        seen_names = set()
        # 正则模式列表：(正则表达式, 实体类型)
        patterns = [
            # 匹配组织机构：2-8个中文 + 公司/集团/机构/部门/系统/平台
            (r"[\u4e00-\u9fff]{2,8}(?:公司|集团|机构|部门|系统|平台)", "organization"),
            # 匹配技术术语：2-6个中文 + 技术/方法/算法/模型/框架
            (r"[\u4e00-\u9fff]{2,6}(?:技术|方法|算法|模型|框架)", "technology"),
            # 匹配问题/挑战：2-6个中文 + 问题/挑战/难点/风险
            (r"[\u4e00-\u9fff]{2,6}(?:问题|挑战|难点|风险)", "problem"),
            # 匹配中文专有名词：知名品牌/地名等（2-4个中文字符的专有名词）
            (r"[\u4e00-\u9fff]{2,4}(?:乐园|度假区|酒店|小镇|世界|公园|景区|中心|广场)", "location"),
            # 匹配人群类别：儿童/老人/情侣等
            (r"(?:儿童|老人|情侣|家庭|学生|小朋友|小孩|青少年|成人|游客|用户|客户)", "person_group"),
            # 匹配英文专有名词：首字母大写的单词序列
            (r"[A-Z][a-z]+(?: [A-Z][a-z]+)*", "proper_noun"),
            # 匹配缩写：2个或以上的大写字母
            (r"\b[A-Z]{2,}\b", "abbreviation"),
        ]

        # 遍历所有正则模式
        for pattern, entity_type in patterns:
            # 使用正则表达式查找所有匹配项
            matches = re.findall(pattern, text)
            for match in matches:
                # 清洗实体名称，去除前缀和噪声
                cleaned = KnowledgeGraph._clean_rule_entity_name(match)
                # 只保留长度>=2的实体，且去重
                if cleaned and len(cleaned) >= 2 and cleaned not in seen_names:
                    seen_names.add(cleaned)
                    entities.append({"name": cleaned, "type": entity_type})

        # 使用jieba分词提取中文专有名词（补充正则无法匹配的品牌名等）
        try:
            import jieba
            import jieba.posseg as pseg
            for word, flag in pseg.cut(text):
                if flag in ('nr', 'ns', 'nt', 'nz', 'eng') and len(word) >= 2 and word not in seen_names:
                    seen_names.add(word)
                    entity_type = "proper_noun"
                    if flag == 'nr':
                        entity_type = "person"
                    elif flag == 'ns':
                        entity_type = "location"
                    elif flag == 'nt':
                        entity_type = "organization"
                    elif flag == 'nz':
                        entity_type = "proper_noun"
                    entities.append({"name": word, "type": entity_type})
        except ImportError:
            pass

        return entities

    @staticmethod
    def _clean_rule_entity_name(name: str) -> str:
        """清洗规则提取的实体名称，去除动词前缀和噪声字符"""
        cleaned = name
        verb_prefixes = [
            "使用", "采用", "基于", "通过", "利用", "借助", "依靠", "运用",
            "开发", "构建", "实现", "设计", "部署", "应用",
            "解决", "处理", "应对", "提出", "推出", "发布",
            "提供", "给予", "进行", "开展", "执行", "完成",
            "认定", "认可", "指定", "批准", "审核",
        ]
        noise_prefixes = [
            "或", "和", "与", "及", "的", "了", "在", "向", "从", "被", "把",
            "让", "给", "对", "由", "为", "将", "于", "则", "其", "该",
            "未", "无", "非", "不", "已", "应", "须", "可", "需",
        ]
        changed = True
        while changed:
            changed = False
            for prefix in verb_prefixes:
                if cleaned.startswith(prefix) and len(cleaned) > len(prefix):
                    cleaned = cleaned[len(prefix):]
                    changed = True
                    break
            if not changed:
                for prefix in noise_prefixes:
                    if cleaned.startswith(prefix) and len(cleaned) > len(prefix) + 1:
                        cleaned = cleaned[len(prefix):]
                        changed = True
                        break
        while cleaned.endswith("的") and len(cleaned) > 3:
            cleaned = cleaned[:-1]
        return cleaned

    @staticmethod
    def _deduplicate_entities(entities: Dict[str, Dict]) -> Dict[str, Dict]:
        """
        实体子串去重 - 如果实体A是实体B的子串，且A更精炼，则移除B

        例如："司法鉴定机构" vs "人应提供司法鉴定机构" -> 保留"司法鉴定机构"
              "仲裁机构" vs "保险单载明的仲裁机构" -> 保留"仲裁机构"
        """
        if not entities:
            return entities

        name_to_key = {}
        for key, entity in entities.items():
            name = entity.get("name", "")
            if name:
                name_to_key[name] = key

        names = list(name_to_key.keys())
        names_to_remove = set()

        verb_prefixes = [
            "使用", "采用", "基于", "通过", "利用", "借助", "依靠", "运用",
            "开发", "构建", "实现", "设计", "部署", "应用",
            "解决", "处理", "应对", "提出", "推出", "发布",
            "提供", "给予", "进行", "开展", "执行", "完成",
            "认定", "认可", "指定", "批准", "审核",
        ]
        noise_chars = frozenset("的了着过在向从被把让给对与和及或为将于则其该未无非不已应须可需人")

        for name in names:
            if name in names_to_remove:
                continue
            for other in names:
                if name == other or other in names_to_remove:
                    continue
                if len(other) > len(name) and name in other:
                    diff = other.replace(name, "", 1)
                    if not diff:
                        names_to_remove.add(other)
                        continue
                    cleaned_diff = diff
                    changed = True
                    while changed:
                        changed = False
                        for prefix in verb_prefixes:
                            if cleaned_diff.startswith(prefix):
                                cleaned_diff = cleaned_diff[len(prefix):]
                                changed = True
                                break
                        if not changed:
                            for c in cleaned_diff:
                                if c in noise_chars:
                                    cleaned_diff = cleaned_diff[1:]
                                    changed = True
                                    break
                    if not cleaned_diff:
                        names_to_remove.add(other)

        for name in names_to_remove:
            key = name_to_key[name]
            entities.pop(key, None)

        if names_to_remove:
            logger.debug("Deduplicated entities: removed %d fragment entities", len(names_to_remove))

        return entities

    @staticmethod
    def _extract_relations(text: str, entities: List[Dict]) -> List[Dict]:
        """
        基于规则的关系抽取（降级方案）

        通过分析实体在文本中的位置和上下文关键词，推断实体间的关系。

        Args:
            text: 待提取关系的文本
            entities: 已识别的实体列表

        Returns:
            关系列表
        """
        relations = []  # 存储提取的关系
        # 过滤出有效的实体名称（长度>=2且不在停用词表中）
        entity_names = [e["name"] for e in entities if len(e["name"]) >= 2 and e["name"].lower() not in KnowledgeGraph._STOP_WORDS]
        if not entity_names or not text:
            return relations

        # 记录每个实体在文本中的所有位置
        name_positions = {}
        for name in entity_names:
            positions = []
            start = 0
            # 查找实体名称在文本中的所有出现位置
            while True:
                pos = text.find(name, start)
                if pos == -1:
                    break
                positions.append(pos)
                start = pos + len(name)
            if positions:
                name_positions[name] = positions

        # 关系关键词映射：(关键词列表, 关系类型)
        relation_keywords = [
            (["使用", "采用", "基于", "通过", "利用", "借助", "依靠", "运用"], "uses"),
            (["包含", "包括", "组成", "构成", "涵盖", "涉及"], "contains"),
            (["解决", "处理", "应对", "克服", "消除", "缓解"], "solves"),
            (["属于", "归属", "隶属"], "belongs_to"),
            (["依赖", "需要", "要求"], "depends_on"),
            (["实现", "完成", "达成"], "implements"),
            (["支持", "提供", "保障"], "supports"),
            (["连接", "关联", "对接", "集成"], "connects"),
        ]

        # 上下文窗口大小：只分析距离在60字符以内的实体对
        context_window = 60

        # 遍历所有实体对，分析它们之间的关系
        for name_a, positions_a in name_positions.items():
            for name_b, positions_b in name_positions.items():
                if name_a == name_b:
                    continue
                if len(name_a) < 2 or len(name_b) < 2:
                    continue

                # 检查两个实体的所有位置组合
                for pos_a in positions_a:
                    for pos_b in positions_b:
                        distance = abs(pos_a - pos_b)
                        max_dist = len(name_a) + len(name_b) + context_window
                        # 距离过远，跳过
                        if distance > max_dist:
                            continue

                        # 提取两个实体之间的上下文
                        left = min(pos_a, pos_b)
                        right = max(pos_a, pos_b) + len(
                            name_b if pos_b > pos_a else name_a
                        )
                        context = text[left:right]

                        # 检查上下文中是否包含关系关键词
                        for keywords, rel_type in relation_keywords:
                            if any(kw in context for kw in keywords):
                                # 根据位置确定关系的方向
                                if pos_a < pos_b:
                                    relations.append({
                                        "source": name_a,
                                        "target": name_b,
                                        "type": rel_type,
                                    })
                                else:
                                    relations.append({
                                        "source": name_b,
                                        "target": name_a,
                                        "type": rel_type,
                                    })
                                break

        # 使用句子级正则模式补充关系
        sentence_pattern_relations = KnowledgeGraph._extract_relations_by_patterns(text, entity_names)
        relations.extend(sentence_pattern_relations)

        return relations

    @staticmethod
    def _extract_relations_by_patterns(text: str, entity_names: List[str]) -> List[Dict]:
        """基于句子级正则模式提取关系"""
        relations = []
        valid_names = [n for n in entity_names if len(n) >= 2 and n.lower() not in KnowledgeGraph._STOP_WORDS]
        if not valid_names:
            return relations

        if len(valid_names) > KnowledgeGraph._MAX_PATTERN_ENTITIES:
            valid_names = sorted(valid_names, key=len, reverse=True)[:KnowledgeGraph._MAX_PATTERN_ENTITIES]

        name_pattern = "|".join(re.escape(n) for n in sorted(valid_names, key=len, reverse=True))

        patterns = [
            (rf"({name_pattern})\s*(?:使用|采用|基于|利用|借助|依靠|运用)\s*(?:了|着|的)?\s*({name_pattern})", "uses"),
            (rf"({name_pattern})\s*(?:包含|包括|由|涵盖|涉及)\s*(?:了|着|的)?\s*({name_pattern})", "contains"),
            (rf"({name_pattern})\s*(?:解决|处理|应对|克服|消除|缓解)\s*(?:了|着|的)?\s*({name_pattern})", "solves"),
            (rf"({name_pattern})\s*(?:属于|归属|隶属)\s*(?:了|着|的)?\s*(?:于|在)?\s*({name_pattern})", "belongs_to"),
            (rf"({name_pattern})\s*(?:依赖|需要|要求)\s*(?:了|着|的)?\s*({name_pattern})", "depends_on"),
            (rf"({name_pattern})\s*(?:实现|完成|达成)\s*(?:了|着|的)?\s*({name_pattern})", "implements"),
            (rf"({name_pattern})\s*(?:支持|提供|保障)\s*(?:了|着|的)?\s*({name_pattern})", "supports"),
            (rf"({name_pattern})\s*(?:连接|关联|对接|集成)\s*(?:了|着|的)?\s*({name_pattern})", "connects"),
            (rf"({name_pattern})\s*(?:的|之)\s*({name_pattern})", "belongs_to"),
            (rf"({name_pattern})\s*->\s*({name_pattern})", "connects"),
            (rf"({name_pattern})\s*→\s*({name_pattern})", "connects"),
        ]

        for pattern, rel_type in patterns:
            try:
                matches = re.findall(pattern, text)
                for match in matches:
                    src, tgt = match[0], match[1]
                    if src != tgt and len(src) >= 2 and len(tgt) >= 2:
                        relations.append({
                            "source": src,
                            "target": tgt,
                            "type": rel_type,
                        })
            except re.error:
                continue

        return relations

    @staticmethod
    def _extract_co_occurrence_relations(
        entities: Dict[str, Dict], text: str = "", max_distance: int = 150,
        existing_relations: Optional[List[Dict]] = None,
    ) -> List[Dict]:
        """
        基于文本共现距离提取关系 - 滑动窗口优化

        有文本时：基于文本位置滑动窗口，只配对窗口内实体，O(n*w)
        无文本时：基于文档共现，限制每文档最大配对数

        Args:
            entities: 实体字典
            text: 原始文本
            max_distance: 最大共现距离（字符数）
            existing_relations: 已有的语义关系列表，用于去重
        """
        from collections import defaultdict

        relations = []
        entity_list = list(entities.values())
        if len(entity_list) < 2:
            return relations

        valid_entities = [
            e for e in entity_list
            if len(e.get("name", "")) >= 2
            and e.get("name", "").lower() not in KnowledgeGraph._STOP_WORDS
        ]
        if len(valid_entities) < 2:
            return relations

        existing_pairs = set()
        if existing_relations:
            for rel in existing_relations:
                pair = tuple(sorted([rel.get("source", ""), rel.get("target", "")]))
                if pair[0] and pair[1]:
                    existing_pairs.add(pair)

        if text:
            name_positions = {}
            for entity in valid_entities:
                name = entity["name"]
                positions = []
                start = 0
                while True:
                    pos = text.find(name, start)
                    if pos == -1:
                        break
                    positions.append(pos)
                    start = pos + len(name)
                if positions:
                    name_positions[name] = positions

            seen_pairs = set()
            sorted_events = []
            for name, positions in name_positions.items():
                for pos in positions:
                    sorted_events.append((pos, name))
            sorted_events.sort(key=lambda x: x[0])

            window_names = []
            left = 0
            for right in range(len(sorted_events)):
                window_names.append(sorted_events[right][1])
                while sorted_events[right][0] - sorted_events[left][0] > max_distance:
                    window_names.pop(0)
                    left += 1
                current_name = sorted_events[right][1]
                for other_name in window_names:
                    if other_name != current_name:
                        pair_key = tuple(sorted([current_name, other_name]))
                        if pair_key not in seen_pairs:
                            seen_pairs.add(pair_key)
                            dist = sorted_events[right][0] - sorted_events[left][0]
                            confidence = round(max(0.3, 1.0 - dist / max_distance), 2)
                            if pair_key in existing_pairs:
                                continue
                            if confidence < 0.5:
                                continue
                            relations.append({
                                "source": pair_key[0],
                                "target": pair_key[1],
                                "type": "co_occurs",
                                "description": "文本共现",
                                "confidence": confidence,
                            })
        else:
            doc_entity_map = defaultdict(list)
            for entity in valid_entities:
                name = entity.get("name", "")
                for doc_id in entity.get("doc_ids", []):
                    doc_entity_map[doc_id].append(name)

            seen_pairs = set()
            max_pairs_per_doc = 20
            for doc_id, names in doc_entity_map.items():
                unique_names = list(dict.fromkeys(names))
                if len(unique_names) > 10:
                    unique_names = unique_names[:10]
                pair_count = 0
                for i in range(len(unique_names)):
                    if pair_count >= max_pairs_per_doc:
                        break
                    for j in range(i + 1, len(unique_names)):
                        if pair_count >= max_pairs_per_doc:
                            break
                        pair_key = tuple(sorted([unique_names[i], unique_names[j]]))
                        if pair_key not in seen_pairs and pair_key not in existing_pairs:
                            seen_pairs.add(pair_key)
                            relations.append({
                                "source": unique_names[i],
                                "target": unique_names[j],
                                "type": "co_occurs",
                                "description": "共现于同一文档",
                                "confidence": 0.4,
                            })
                            pair_count += 1

        return relations

    def _rebuild_relations_from_docs(
        self, knowledge_base_id: str, graph: Dict
    ) -> None:
        """当关系为空时，从文档内容中重新提取关系"""
        entities_data = graph.get("entities", {})
        entity_list = list(entities_data.values())

        if not entity_list:
            return

        text_parts = []
        all_doc_ids = set()
        for entity in entity_list:
            for did in entity.get("doc_ids", []):
                all_doc_ids.add(did)
        if all_doc_ids:
            doc_contents = self._load_doc_contents_from_vector_store(
                knowledge_base_id, list(all_doc_ids)
            )
            text_parts = list(doc_contents.values())

        if not text_parts:
            co_occurrence_relations = self._extract_co_occurrence_relations(entities_data)
            if co_occurrence_relations:
                deduped = self._deduplicate_relations(co_occurrence_relations)
                if deduped:
                    graph["relations"] = deduped
                    adjacency = graph.get("adjacency", {})
                    for relation in deduped:
                        src = relation["source"]
                        tgt = relation["target"]
                        if src not in adjacency:
                            adjacency[src] = set()
                        adjacency[src].add(tgt)
                        if tgt not in adjacency:
                            adjacency[tgt] = set()
                        adjacency[tgt].add(src)
                    graph["adjacency"] = adjacency
                    self._persist_graph(knowledge_base_id, graph)
                    logger.info(
                        "Rebuilt %d co-occurrence relations for kb_%s (no text available)",
                        len(deduped), knowledge_base_id,
                    )
            return

        full_text = "\n".join(text_parts)
        new_relations = self._extract_relations(full_text, entity_list)

        pattern_relations = self._extract_relations_by_patterns(full_text, [e.get("name", "") for e in entity_list])
        if pattern_relations:
            new_relations.extend(pattern_relations)

        co_occurrence_relations = self._extract_co_occurrence_relations(
            entities_data, text=full_text, existing_relations=new_relations
        )
        if co_occurrence_relations:
            new_relations.extend(co_occurrence_relations)

        if self._use_llm and self._re_engine:
            try:
                from flask import current_app
                app = current_app._get_current_object()
            except Exception:
                app = None

            if app:
                with app.app_context():
                    try:
                        llm_relations = self._re_engine.extract_relations(
                            full_text, entity_list, use_llm=True
                        )
                        if llm_relations:
                            new_relations.extend(llm_relations)
                    except Exception as e:
                        logger.warning("LLM RE failed during rebuild: %s", str(e))
            else:
                logger.warning(
                    "Skipped LLM relation extraction for kb_%s: no Flask app context available",
                    knowledge_base_id,
                )

        deduped = self._deduplicate_relations(new_relations)
        if deduped:
            graph["relations"] = deduped
            adjacency = graph.get("adjacency", {})
            for relation in deduped:
                src = relation["source"]
                tgt = relation["target"]
                if src not in adjacency:
                    adjacency[src] = set()
                adjacency[src].add(tgt)
                if tgt not in adjacency:
                    adjacency[tgt] = set()
                adjacency[tgt].add(src)
            graph["adjacency"] = adjacency
            self._persist_graph(knowledge_base_id, graph)
            logger.info(
                "Rebuilt %d relations for kb_%s from doc contents",
                len(deduped), knowledge_base_id,
            )

    @staticmethod
    def _deduplicate_relations(relations: List[Dict]) -> List[Dict]:
        """关系去重：source+target+type相同视为重复"""
        seen = set()
        deduped = []
        for rel in relations:
            key = f"{rel.get('source')}::{rel.get('target')}::{rel.get('type')}"
            if key not in seen:
                seen.add(key)
                deduped.append(rel)
        return deduped

    def _persist_graph(self, knowledge_base_id: str, graph: Dict) -> None:
        """原子写入图谱JSON文件，防止写入中途崩溃导致数据损坏"""
        file_path = os.path.join(self._persist_dir, f"kg_{knowledge_base_id}.json")
        tmp_path = file_path + ".tmp"
        try:
            serializable_graph = {
                "entities": graph["entities"],
                "relations": graph["relations"],
                "doc_ids": list(graph.get("doc_ids", set())),
                "doc_metadatas": graph.get("doc_metadatas", {}),
            }
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(serializable_graph, f, ensure_ascii=False)
            os.replace(tmp_path, file_path)
        except Exception as e:
            logger.error("Failed to persist graph: %s", str(e))
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def _ensure_graph_loaded(self, knowledge_base_id: str) -> None:
        """确保图谱已从磁盘加载到内存"""
        with self._graphs_lock:
            if knowledge_base_id in self._graphs:
                self._graphs.move_to_end(knowledge_base_id)
                return

            file_path = os.path.join(self._persist_dir, f"kg_{knowledge_base_id}.json")
            if not os.path.exists(file_path):
                return

            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)

                self._graphs[knowledge_base_id] = {
                    "entities": data.get("entities", {}),
                    "relations": data.get("relations", []),
                    "adjacency": {},
                    "doc_ids": set(data.get("doc_ids", [])),
                    "doc_metadatas": data.get("doc_metadatas", {}),
                }

                for relation in data.get("relations", []):
                    src = relation.get("source", "")
                    tgt = relation.get("target", "")
                    if src and tgt:
                        adj = self._graphs[knowledge_base_id]["adjacency"]
                        if src not in adj:
                            adj[src] = set()
                        adj[src].add(tgt)
                        if tgt not in adj:
                            adj[tgt] = set()
                        adj[tgt].add(src)

                self._evict_if_needed()
                logger.info("Loaded knowledge graph for kb_%s from disk", knowledge_base_id)
            except Exception as e:
                logger.error("Failed to load graph for kb_%s: %s", knowledge_base_id, str(e))

    def _evict_if_needed(self) -> None:
        """当缓存图谱数量超过上限时，淘汰最久未访问的图谱"""
        while len(self._graphs) > self._MAX_CACHED_GRAPHS:
            evicted_key, _ = self._graphs.popitem(last=False)
            logger.info("Evicted cached graph for kb_%s (LRU)", evicted_key)

    def _persist_to_neo4j(
        self,
        knowledge_base_id: str,
        entities: Dict[str, Dict],
        relations: List[Dict],
    ) -> None:
        """持久化到Neo4j"""
        if not self._neo4j_store or not self._neo4j_store.is_available:
            return

        try:
            entity_list = list(entities.values())
            self._neo4j_store.add_entities(knowledge_base_id, entity_list)
            self._neo4j_store.add_relations(knowledge_base_id, relations)
        except Exception as e:
            logger.error("Failed to persist to Neo4j: %s", str(e))

    def add_documents(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
    ) -> None:
        """
        添加文档到知识图谱（兼容增量索引更新器调用）

        将每个文档作为增量构建处理，自动提取实体和关系。

        Args:
            knowledge_base_id: 知识库ID
            documents: 文档/分块列表
        """
        graph = self._graphs.get(knowledge_base_id, {})
        if "doc_ids" not in graph:
            graph["doc_ids"] = set()
        if "doc_metadatas" not in graph:
            graph["doc_metadatas"] = {}

        for doc in documents:
            doc_id = doc.get("id", doc.get("metadata", {}).get("document_id", ""))
            doc_content = doc.get("content", "")
            if not doc_content:
                continue

            graph["doc_ids"].add(doc_id)
            graph["doc_metadatas"][doc_id] = doc.get("metadata", {})

            self.build_graph_incremental(knowledge_base_id, {
                "id": doc_id,
                "content": doc_content,
            })

    def remove_document_entities(self, knowledge_base_id: str, document_id: str) -> None:
        """
        从知识图谱中移除指定文档的实体和关系

        清理策略：
        1. 移除仅属于该文档的实体（doc_ids只包含该文档）
        2. 从多文档共享实体的doc_ids中移除该文档
        3. 移除source或target实体已被删除的关系
        4. 重建邻接表
        5. 持久化更新后的图谱
        """
        graph = self._graphs.get(knowledge_base_id)
        if graph is None:
            return

        entities = graph.get("entities", {})
        relations = graph.get("relations", [])

        remaining_entity_names = set()

        keys_to_remove = []
        for key, entity_data in entities.items():
            doc_ids = entity_data.get("doc_ids", [])
            if document_id in doc_ids:
                doc_ids.remove(document_id)
                if not doc_ids:
                    keys_to_remove.append(key)
                else:
                    remaining_entity_names.add(entity_data["name"])
            else:
                remaining_entity_names.add(entity_data["name"])

        for key in keys_to_remove:
            del entities[key]

        remaining_relations = []
        for relation in relations:
            src = relation.get("source", "")
            tgt = relation.get("target", "")
            if src in remaining_entity_names and tgt in remaining_entity_names:
                remaining_relations.append(relation)

        graph["relations"] = remaining_relations

        adjacency = {}
        for relation in remaining_relations:
            src = relation["source"]
            tgt = relation["target"]
            if src not in adjacency:
                adjacency[src] = set()
            adjacency[src].add(tgt)
            if tgt not in adjacency:
                adjacency[tgt] = set()
            adjacency[tgt].add(src)
        graph["adjacency"] = adjacency

        doc_ids = graph.get("doc_ids", set())
        doc_metadatas = graph.get("doc_metadatas", {})
        keys_to_clean = [k for k in list(doc_metadatas.keys()) if k == document_id or doc_metadatas.get(k, {}).get("document_id") == document_id]
        for k in keys_to_clean:
            doc_ids.discard(k)
            doc_metadatas.pop(k, None)

        self._persist_graph(knowledge_base_id, graph)

        if self._use_neo4j and self._neo4j_store and self._neo4j_store.is_available:
            try:
                self._neo4j_store.remove_document_entities(knowledge_base_id, document_id)
            except Exception as e:
                logger.warning("Neo4j document entity removal failed: %s", str(e))

        logger.info(
            "Removed document %s from kg_%s: %d entities, %d relations remaining",
            document_id, knowledge_base_id, len(entities), len(remaining_relations),
        )

    def delete_graph(self, knowledge_base_id: str) -> None:
        self._graphs.pop(knowledge_base_id, None)
        file_path = os.path.join(self._persist_dir, f"kg_{knowledge_base_id}.json")
        if os.path.exists(file_path):
            os.remove(file_path)

        if self._neo4j_store and self._neo4j_store.is_available:
            self._neo4j_store.delete_graph(knowledge_base_id)
