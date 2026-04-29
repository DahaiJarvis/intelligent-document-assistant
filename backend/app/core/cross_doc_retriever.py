"""
跨文档关联检索引擎

基于知识图谱实现跨文档关联发现和检索，支持：
1. 基于知识图谱的关联检索：沿实体关系边发现关联文档
2. 多文档联合问答：跨文档信息整合回答
3. 文档间矛盾/冲突检测：自动发现文档间的不一致
4. 关联强度计算：基于路径长度和关系类型的关联度评估

技术指标：
- 基于知识图谱的关联检索，相关文档召回率>80%
"""

import re
import time
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger


class CrossDocRetriever(SingletonService):
    """
    跨文档关联检索引擎

    核心策略：
    1. 实体关联：通过共享实体发现关联文档
    2. 关系推理：沿知识图谱关系边进行多跳推理
    3. 语义相似：基于向量相似度的文档关联
    4. 冲突检测：识别文档间的信息矛盾
    """

    # 关系类型权重，用于关联强度计算
    RELATION_WEIGHTS = {
        "签署": 0.9,
        "合作": 0.8,
        "供应": 0.8,
        "包含": 0.7,
        "引用": 0.7,
        "关联": 0.6,
        "属于": 0.6,
        "提及": 0.5,
        "相关": 0.4,
    }

    # 默认关系权重
    DEFAULT_RELATION_WEIGHT = 0.5

    # 路径衰减因子
    PATH_DECAY_FACTOR = 0.7

    def initialize(self):
        self._kg = None
        self._vector_store = None
        self._llm_client = None
        try:
            from app.core.knowledge_graph import KnowledgeGraph
            self._kg = KnowledgeGraph.get_instance()
        except Exception:
            logger.warning("KnowledgeGraph not available")
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception:
            logger.warning("LLMClient not available for cross-doc retrieval")
        logger.info("CrossDocRetriever initialized")

    def find_related_documents(
        self,
        document_id: str,
        knowledge_base_id: Optional[str] = None,
        max_hops: int = 3,
        top_k: int = 10,
        min_strength: float = 0.3,
    ) -> Dict[str, Any]:
        """
        基于知识图谱查找关联文档

        Args:
            document_id: 源文档ID
            knowledge_base_id: 知识库ID，限定检索范围
            max_hops: 最大跳数，控制推理深度
            top_k: 返回前K个关联文档
            min_strength: 最小关联强度阈值

        Returns:
            关联文档列表，包含关联路径、关联强度、关联类型
        """
        start_time = time.time()

        if not self._kg:
            return {
                "document_id": document_id,
                "related_documents": [],
                "error": "知识图谱引擎不可用",
            }

        doc_entities = self._get_document_entities(document_id)
        if not doc_entities:
            return {
                "document_id": document_id,
                "related_documents": [],
                "message": "未找到文档实体信息",
            }

        related_docs = {}
        for entity in doc_entities:
            entity_name = entity.get("name", "")
            entity_type = entity.get("type", "")

            connected = self._get_connected_entities(entity_name, entity_type, max_hops)

            for conn_entity, path_info in connected.items():
                conn_doc_ids = self._get_entity_documents(conn_entity)
                for conn_doc_id in conn_doc_ids:
                    if conn_doc_id == document_id:
                        continue
                    if knowledge_base_id:
                        if not self._doc_in_kb(conn_doc_id, knowledge_base_id):
                            continue

                    strength = self._calculate_strength(path_info)
                    if strength < min_strength:
                        continue

                    if conn_doc_id in related_docs:
                        related_docs[conn_doc_id]["strength"] = max(
                            related_docs[conn_doc_id]["strength"], strength
                        )
                        related_docs[conn_doc_id]["paths"].append(path_info)
                    else:
                        related_docs[conn_doc_id] = {
                            "document_id": conn_doc_id,
                            "strength": strength,
                            "paths": [path_info],
                            "relation_type": path_info.get("relation_type", "unknown"),
                        }

        sorted_docs = sorted(
            related_docs.values(),
            key=lambda x: x["strength"],
            reverse=True,
        )[:top_k]

        result = {
            "document_id": document_id,
            "related_documents": sorted_docs,
            "total_found": len(related_docs),
            "returned": len(sorted_docs),
            "processing_time": round(time.time() - start_time, 3),
        }

        logger.info(
            "Cross-doc retrieval: doc=%s, found=%d, returned=%d, time=%.3fs",
            document_id, len(related_docs), len(sorted_docs), time.time() - start_time,
        )
        return result

    def multi_doc_query(
        self,
        query: str,
        knowledge_base_ids: Optional[List[str]] = None,
        max_documents: int = 5,
    ) -> Dict[str, Any]:
        """
        多文档联合问答

        基于查询在多个文档中检索相关信息，整合后生成回答

        Args:
            query: 用户查询
            knowledge_base_ids: 知识库ID列表
            max_documents: 最大关联文档数

        Returns:
            多文档联合回答结果
        """
        start_time = time.time()

        query_entities = self._extract_query_entities(query)

        doc_scores = defaultdict(float)
        doc_evidence = defaultdict(list)

        for entity_name, entity_type in query_entities:
            entity_docs = self._get_entity_documents(entity_name)
            for doc_id in entity_docs:
                doc_scores[doc_id] += 1.0
                doc_evidence[doc_id].append({
                    "entity": entity_name,
                    "type": entity_type,
                    "match_type": "entity_exact",
                })

            if self._kg:
                connected = self._get_connected_entities(entity_name, entity_type, max_hops=2)
                for conn_entity, path_info in connected.items():
                    conn_docs = self._get_entity_documents(conn_entity)
                    strength = self._calculate_strength(path_info) * 0.5
                    for doc_id in conn_docs:
                        doc_scores[doc_id] += strength
                        doc_evidence[doc_id].append({
                            "entity": conn_entity,
                            "type": "inferred",
                            "match_type": "entity_inferred",
                            "path": path_info.get("path", []),
                        })

        if knowledge_base_ids:
            doc_scores = {
                doc_id: score
                for doc_id, score in doc_scores.items()
                if any(self._doc_in_kb(doc_id, kb_id) for kb_id in knowledge_base_ids)
            }

        sorted_docs = sorted(doc_scores.items(), key=lambda x: x[1], reverse=True)[
            :max_documents
        ]

        result_docs = []
        for doc_id, score in sorted_docs:
            result_docs.append({
                "document_id": doc_id,
                "relevance_score": round(score, 4),
                "evidence": doc_evidence.get(doc_id, []),
            })

        answer = ""
        if self._llm_client and result_docs:
            answer = self._generate_multi_doc_answer(query, result_docs)

        result = {
            "query": query,
            "query_entities": [
                {"name": name, "type": etype} for name, etype in query_entities
            ],
            "related_documents": result_docs,
            "answer": answer,
            "total_documents_searched": len(doc_scores),
            "processing_time": round(time.time() - start_time, 3),
        }

        logger.info(
            "Multi-doc query: query='%s...', docs=%d, time=%.3fs",
            query[:20], len(result_docs), time.time() - start_time,
        )
        return result

    def detect_conflicts(
        self,
        document_ids: List[str],
        check_fields: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        检测文档间的矛盾和冲突

        通过对比共享实体在不同文档中的属性值，发现信息不一致

        Args:
            document_ids: 待检测的文档ID列表
            check_fields: 需要检查的字段列表

        Returns:
            冲突检测结果
        """
        start_time = time.time()

        doc_entity_map = {}
        for doc_id in document_ids:
            entities = self._get_document_entities(doc_id)
            doc_entity_map[doc_id] = entities

        shared_entities = self._find_shared_entities(doc_entity_map)

        conflicts = []
        for entity_name, doc_list in shared_entities.items():
            if len(doc_list) < 2:
                continue

            entity_values = {}
            for doc_id in doc_list:
                entities = doc_entity_map.get(doc_id, [])
                for entity in entities:
                    if entity.get("name") == entity_name:
                        entity_values[doc_id] = entity.get("attributes", {})
                        break

            if len(entity_values) < 2:
                continue

            for attr_key in set().union(*[v.keys() for v in entity_values.values()]):
                if check_fields and attr_key not in check_fields:
                    continue

                values = {
                    doc_id: v.get(attr_key)
                    for doc_id, v in entity_values.items()
                    if attr_key in v
                }
                unique_vals = set(str(v) for v in values.values() if v is not None)
                if len(unique_vals) > 1:
                    conflicts.append({
                        "entity": entity_name,
                        "attribute": attr_key,
                        "conflict_type": "value_mismatch",
                        "conflicting_docs": values,
                        "description": f"实体[{entity_name}]的属性[{attr_key}]在不同文档中不一致",
                    })

        result = {
            "document_ids": document_ids,
            "conflicts": conflicts,
            "conflict_count": len(conflicts),
            "shared_entity_count": len(shared_entities),
            "processing_time": round(time.time() - start_time, 3),
        }

        logger.info(
            "Conflict detection: %d docs, %d shared entities, %d conflicts",
            len(document_ids), len(shared_entities), len(conflicts),
        )
        return result

    def get_entity_relations(
        self,
        entity_name: str,
        knowledge_base_id: Optional[str] = None,
        max_depth: int = 2,
    ) -> Dict[str, Any]:
        """
        获取实体的关联关系图

        Args:
            entity_name: 实体名称
            knowledge_base_id: 知识库ID
            max_depth: 最大展开深度

        Returns:
            实体关联关系图数据
        """
        nodes = {}
        edges = []

        self._traverse_entity(entity_name, None, 0, max_depth, nodes, edges, knowledge_base_id)

        return {
            "center_entity": entity_name,
            "nodes": list(nodes.values()),
            "edges": edges,
            "node_count": len(nodes),
            "edge_count": len(edges),
        }

    def _get_document_entities(self, document_id: str) -> List[Dict]:
        """获取文档中的实体列表"""
        if not self._kg:
            return []

        graphs = self._kg._graphs
        for kb_id, graph_data in graphs.items():
            entities = graph_data.get("entities", {})
            doc_entities = []
            for entity_key, entity_data in entities.items():
                doc_ids = entity_data.get("doc_ids", [])
                if document_id in doc_ids:
                    doc_entities.append(entity_data)
            if doc_entities:
                return doc_entities

        return []

    def _get_entity_documents(self, entity_name: str) -> List[str]:
        """获取包含指定实体的文档ID列表"""
        if not self._kg:
            return []

        doc_ids = []
        graphs = self._kg._graphs
        for kb_id, graph_data in graphs.items():
            entities = graph_data.get("entities", {})
            for entity_key, entity_data in entities.items():
                if entity_data.get("name") == entity_name:
                    doc_ids.extend(entity_data.get("doc_ids", []))

        return list(set(doc_ids))

    def _get_connected_entities(
        self,
        entity_name: str,
        entity_type: str,
        max_hops: int,
    ) -> Dict[str, Dict]:
        """获取与指定实体相连的实体及其路径信息"""
        connected = {}

        if not self._kg:
            return connected

        graphs = self._kg._graphs
        for kb_id, graph_data in graphs.items():
            adjacency = graph_data.get("adjacency", {})
            relations = graph_data.get("relations", [])

            visited = set()
            queue = [(entity_name, 0, [])]

            while queue:
                current, hops, path = queue.pop(0)
                if current in visited or hops > max_hops:
                    continue
                visited.add(current)

                neighbors = adjacency.get(current, [])
                for neighbor in neighbors:
                    if neighbor not in visited:
                        relation_type = self._find_relation_type(
                            current, neighbor, relations
                        )
                        new_path = path + [
                            {"entity": current, "relation": relation_type, "target": neighbor}
                        ]
                        strength = self.PATH_DECAY_FACTOR ** (hops + 1)

                        if neighbor not in connected:
                            connected[neighbor] = {
                                "path": new_path,
                                "hops": hops + 1,
                                "relation_type": relation_type,
                                "strength": strength,
                            }
                        else:
                            if strength > connected[neighbor]["strength"]:
                                connected[neighbor]["strength"] = strength
                                connected[neighbor]["path"] = new_path

                        if hops + 1 < max_hops:
                            queue.append((neighbor, hops + 1, new_path))

        return connected

    def _find_relation_type(
        self,
        source: str,
        target: str,
        relations: List[Dict],
    ) -> str:
        """查找两个实体间的关系类型"""
        for rel in relations:
            if rel.get("source") == source and rel.get("target") == target:
                return rel.get("relation", "related")
            if rel.get("source") == target and rel.get("target") == source:
                return rel.get("relation", "related")
        return "related"

    def _calculate_strength(self, path_info: Dict) -> float:
        """计算关联强度"""
        hops = path_info.get("hops", 1)
        relation_type = path_info.get("relation_type", "related")

        base_weight = self.RELATION_WEIGHTS.get(
            relation_type, self.DEFAULT_RELATION_WEIGHT
        )
        strength = base_weight * (self.PATH_DECAY_FACTOR ** (hops - 1))

        return round(min(strength, 1.0), 4)

    def _doc_in_kb(self, doc_id: str, kb_id: str) -> bool:
        """检查文档是否属于指定知识库"""
        if not self._kg:
            return False
        graphs = self._kg._graphs
        if kb_id in graphs:
            entities = graphs[kb_id].get("entities", {})
            for entity_data in entities.values():
                if doc_id in entity_data.get("doc_ids", []):
                    return True
        return False

    def _extract_query_entities(self, query: str) -> List[Tuple[str, str]]:
        """从查询中提取实体"""
        entities = []

        org_pattern = re.compile(r"[\u4e00-\u9fff]{2,8}(?:公司|集团|银行|保险|基金|证券|科技|有限)")
        for match in org_pattern.finditer(query):
            entities.append((match.group(), "organization"))

        person_pattern = re.compile(r"(?:张|王|李|赵|刘|陈|杨|黄|周|吴|徐|孙|马|朱|胡|郭|林|何|高|罗)[\u4e00-\u9fff]{1,2}")
        for match in person_pattern.finditer(query):
            entities.append((match.group(), "person"))

        project_pattern = re.compile(r"[\u4e00-\u9fff]{2,6}(?:项目|工程|计划|方案)")
        for match in project_pattern.finditer(query):
            entities.append((match.group(), "project"))

        amount_pattern = re.compile(r"[\d,，.]+万?元")
        for match in amount_pattern.finditer(query):
            entities.append((match.group(), "amount"))

        if not entities:
            words = re.findall(r"[\u4e00-\u9fff]{2,}", query)
            for word in words[:5]:
                entities.append((word, "keyword"))

        return entities

    def _find_shared_entities(
        self,
        doc_entity_map: Dict[str, List[Dict]],
    ) -> Dict[str, List[str]]:
        """找出多个文档共享的实体"""
        entity_docs = defaultdict(list)
        for doc_id, entities in doc_entity_map.items():
            for entity in entities:
                name = entity.get("name", "")
                if name:
                    entity_docs[name].append(doc_id)

        return {
            name: docs
            for name, docs in entity_docs.items()
            if len(set(docs)) >= 2
        }

    def _traverse_entity(
        self,
        entity_name: str,
        from_relation: Optional[str],
        depth: int,
        max_depth: int,
        nodes: Dict[str, Dict],
        edges: List[Dict],
        kb_id: Optional[str],
    ) -> None:
        """递归遍历实体关系图"""
        if depth > max_depth or entity_name in nodes:
            return

        nodes[entity_name] = {
            "id": entity_name,
            "name": entity_name,
            "depth": depth,
        }

        if not self._kg:
            return

        graphs = self._kg._graphs
        for current_kb_id, graph_data in graphs.items():
            if kb_id and current_kb_id != kb_id:
                continue

            adjacency = graph_data.get("adjacency", {})
            relations = graph_data.get("relations", [])

            neighbors = adjacency.get(entity_name, [])
            for neighbor in neighbors:
                relation_type = self._find_relation_type(
                    entity_name, neighbor, relations
                )
                edges.append({
                    "source": entity_name,
                    "target": neighbor,
                    "relation": relation_type,
                    "weight": self.RELATION_WEIGHTS.get(
                        relation_type, self.DEFAULT_RELATION_WEIGHT
                    ),
                })

                self._traverse_entity(
                    neighbor, relation_type, depth + 1, max_depth,
                    nodes, edges, kb_id,
                )

    def _generate_multi_doc_answer(
        self,
        query: str,
        related_docs: List[Dict],
    ) -> str:
        """使用LLM生成多文档联合回答"""
        if not self._llm_client:
            return ""

        doc_context = ""
        for i, doc in enumerate(related_docs[:3], 1):
            doc_context += f"\n文档{i}(ID: {doc['document_id']}): 相关度={doc['relevance_score']}\n"
            for evidence in doc.get("evidence", [])[:3]:
                doc_context += f"  - 实体: {evidence.get('entity', 'unknown')}\n"

        prompt = f"""基于以下多文档关联信息，回答用户问题。

用户问题：{query}

关联文档信息：{doc_context}

请综合多个文档的信息，给出完整的回答。如果文档间存在矛盾，请指出。"""

        try:
            return self._llm_client.generate(prompt, max_tokens=800)
        except Exception as e:
            logger.warning("Multi-doc answer generation failed: %s", str(e))
            return ""
