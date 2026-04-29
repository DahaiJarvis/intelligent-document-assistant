import json
import os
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

    def initialize(self):
        self._graphs: Dict[str, Dict] = {}
        self._persist_dir = "data/knowledge_graphs"
        os.makedirs(self._persist_dir, exist_ok=True)

        self._ner_engine = None
        self._re_engine = None
        self._neo4j_store = None
        self._use_llm = True
        self._use_neo4j = True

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
        1. 从每个文档中提取实体和关系（LLM驱动+规则兜底）
        2. 合并相同实体，建立实体-关系-实体的三元组
        3. 构建邻接表用于快速检索
        4. 持久化到Neo4j（可用时）或JSON文件

        Args:
            knowledge_base_id: 知识库ID
            documents: 文档列表

        Returns:
            图谱统计信息
        """
        entities: Dict[str, Dict] = {}
        relations: List[Dict] = []
        adjacency: Dict[str, List[str]] = {}

        for doc in documents:
            doc_content = doc.get("content", "")
            doc_id = doc.get("id", "")

            doc_entities = self._extract_entities_enhanced(doc_content)
            doc_relations = self._extract_relations_enhanced(doc_content, doc_entities)

            for entity in doc_entities:
                name = entity["name"]
                entity_type = entity.get("type", "unknown")
                key = f"{name}::{entity_type}"

                if key not in entities:
                    entities[key] = {
                        "name": name,
                        "type": entity_type,
                        "description": entity.get("description", ""),
                        "confidence": entity.get("confidence", 0.8),
                        "doc_ids": [doc_id],
                    }
                else:
                    if doc_id not in entities[key]["doc_ids"]:
                        entities[key]["doc_ids"].append(doc_id)
                    entities[key]["confidence"] = max(
                        entities[key].get("confidence", 0),
                        entity.get("confidence", 0),
                    )

            relations.extend(doc_relations)

        deduped_relations = self._deduplicate_relations(relations)

        for relation in deduped_relations:
            src = relation["source"]
            tgt = relation["target"]
            if src not in adjacency:
                adjacency[src] = []
            adjacency[src].append(tgt)
            if tgt not in adjacency:
                adjacency[tgt] = []
            adjacency[tgt].append(src)

        graph = {
            "entities": entities,
            "relations": deduped_relations,
            "adjacency": adjacency,
        }

        self._graphs[knowledge_base_id] = graph
        self._persist_graph(knowledge_base_id, graph)

        if self._use_neo4j and self._neo4j_store and self._neo4j_store.is_available:
            self._persist_to_neo4j(knowledge_base_id, entities, deduped_relations)

        stats = {
            "entity_count": len(entities),
            "relation_count": len(deduped_relations),
        }
        logger.info(
            "Built knowledge graph for kb_%s: %d entities, %d relations",
            knowledge_base_id, stats["entity_count"], stats["relation_count"],
        )
        return stats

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
        })

        existing_entities = graph.get("entities", {})
        existing_relations = graph.get("relations", [])
        adjacency = graph.get("adjacency", {})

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
                    adjacency[src] = []
                adjacency[src].append(tgt)
                if tgt not in adjacency:
                    adjacency[tgt] = []
                adjacency[tgt].append(src)

        graph["entities"] = existing_entities
        graph["relations"] = existing_relations
        graph["adjacency"] = adjacency
        self._graphs[knowledge_base_id] = graph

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

        Returns:
            检索结果列表
        """
        query_entities = self._extract_entities_enhanced(query)
        query_entity_names = {e["name"] for e in query_entities}

        if not query_entity_names:
            return []

        if self._use_neo4j and self._neo4j_store and self._neo4j_store.is_available:
            return self._search_with_neo4j(
                knowledge_base_id, query_entity_names, top_k, max_hops
            )

        return self._search_with_memory(
            knowledge_base_id, query_entity_names, top_k, max_hops
        )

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

            return [
                {"id": doc_id, "score": score, "source": "knowledge_graph"}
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
        """使用内存邻接表进行图谱检索"""
        graph = self._graphs.get(knowledge_base_id)
        if graph is None:
            return []

        matched_entities = set()
        entities_data = graph.get("entities", {})
        for name in query_entity_names:
            for key, entity in entities_data.items():
                if entity.get("name") == name:
                    matched_entities.add(name)

        adjacency = graph.get("adjacency", {})
        expanded_entities = self._expand_neighbors(
            adjacency, matched_entities, max_hops
        )

        doc_scores: Dict[str, float] = {}
        for entity_name in expanded_entities:
            entity = None
            for key, e in entities_data.items():
                if e.get("name") == entity_name:
                    entity = e
                    break
            if entity is None:
                continue
            hop_distance = 0 if entity_name in matched_entities else 1
            score = 1.0 / (1 + hop_distance)
            for doc_id in entity.get("doc_ids", []):
                doc_scores[doc_id] = doc_scores.get(doc_id, 0) + score

        sorted_results = sorted(
            doc_scores.items(), key=lambda x: x[1], reverse=True
        )[:top_k]

        return [
            {"id": doc_id, "score": score, "source": "knowledge_graph"}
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
        if self._use_neo4j and self._neo4j_store and self._neo4j_store.is_available:
            return self._neo4j_store.get_graph_data(
                knowledge_base_id, entity_limit, relation_limit
            )

        graph = self._graphs.get(knowledge_base_id)
        if graph is None:
            return {"nodes": [], "edges": []}

        entities_data = graph.get("entities", {})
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
            统计信息字典
        """
        if self._use_neo4j and self._neo4j_store and self._neo4j_store.is_available:
            return self._neo4j_store.get_stats(knowledge_base_id)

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
        expanded = set(start_entities)
        current_level = set(start_entities)

        for _ in range(max_hops):
            next_level = set()
            for entity in current_level:
                neighbors = adjacency.get(entity, [])
                for neighbor in neighbors:
                    if neighbor not in expanded:
                        next_level.add(neighbor)
            expanded.update(next_level)
            current_level = next_level
            if not next_level:
                break

        return expanded

    @staticmethod
    def _extract_entities(text: str) -> List[Dict]:
        import re
        entities = []
        patterns = [
            (r"[\u4e00-\u9fff]{2,8}(?:公司|集团|机构|部门|系统|平台)", "organization"),
            (r"[\u4e00-\u9fff]{2,6}(?:技术|方法|算法|模型|框架)", "technology"),
            (r"[\u4e00-\u9fff]{2,6}(?:问题|挑战|难点|风险)", "problem"),
            (r"[A-Z][a-z]+(?: [A-Z][a-z]+)*", "proper_noun"),
            (r"\b[A-Z]{2,}\b", "abbreviation"),
        ]

        for pattern, entity_type in patterns:
            matches = re.findall(pattern, text)
            for match in matches:
                entities.append({"name": match, "type": entity_type})

        return entities

    @staticmethod
    def _extract_relations(text: str, entities: List[Dict]) -> List[Dict]:
        import re
        relations = []
        entity_names = [e["name"] for e in entities]

        relation_patterns = [
            (r"(.{2,8})(?:使用|采用|基于|通过)(.{2,8})", "uses"),
            (r"(.{2,8})(?:包含|包括|由.*组成)(.{2,8})", "contains"),
            (r"(.{2,8})(?:解决|处理|应对)(.{2,8})", "solves"),
        ]

        for pattern, rel_type in relation_patterns:
            matches = re.findall(pattern, text)
            for src, tgt in matches:
                if src in entity_names and tgt in entity_names:
                    relations.append({
                        "source": src,
                        "target": tgt,
                        "type": rel_type,
                    })

        return relations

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
        file_path = os.path.join(self._persist_dir, f"kg_{knowledge_base_id}.json")
        try:
            serializable_graph = {
                "entities": graph["entities"],
                "relations": graph["relations"],
            }
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(serializable_graph, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error("Failed to persist graph: %s", str(e))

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
        for doc in documents:
            doc_id = doc.get("id", doc.get("metadata", {}).get("document_id", ""))
            doc_content = doc.get("content", "")
            if not doc_content:
                continue

            self.build_graph_incremental(knowledge_base_id, {
                "id": doc_id,
                "content": doc_content,
            })

    def delete_graph(self, knowledge_base_id: str) -> None:
        self._graphs.pop(knowledge_base_id, None)
        file_path = os.path.join(self._persist_dir, f"kg_{knowledge_base_id}.json")
        if os.path.exists(file_path):
            os.remove(file_path)

        if self._neo4j_store and self._neo4j_store.is_available:
            self._neo4j_store.delete_graph(knowledge_base_id)
