import json
import os
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger


class KnowledgeGraph(SingletonService):
    """
    知识图谱 - 结构化知识表示与多跳检索

    核心职责：
    1. 实体识别与抽取：从文档中提取实体和关系
    2. 图谱构建：构建实体-关系-实体的三元组
    3. 多跳邻居扩展：从查询实体出发，沿关系边扩展相关实体
    4. 图谱检索：基于实体匹配和关系推理的检索

    与向量检索的融合方式：
    - 图谱检索提供结构化的关联信息
    - 向量检索提供语义相似性信息
    - 两者通过RRF融合排序，取长补短
    """

    def initialize(self):
        self._graphs: Dict[str, Dict] = {}
        self._persist_dir = "data/knowledge_graphs"
        os.makedirs(self._persist_dir, exist_ok=True)
        logger.info("KnowledgeGraph initialized")

    def build_graph(
        self,
        knowledge_base_id: str,
        documents: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        从文档中构建知识图谱

        处理流程：
        1. 从每个文档中提取实体和关系
        2. 合并相同实体，建立实体-关系-实体三元组
        3. 构建邻接表用于快速检索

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
            doc_entities = self._extract_entities(doc.get("content", ""))
            doc_relations = self._extract_relations(doc.get("content", ""), doc_entities)

            for entity in doc_entities:
                name = entity["name"]
                if name not in entities:
                    entities[name] = {
                        "name": name,
                        "type": entity.get("type", "unknown"),
                        "doc_ids": [doc["id"]],
                    }
                else:
                    entities[name]["doc_ids"].append(doc["id"])

            relations.extend(doc_relations)

        for relation in relations:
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
            "relations": relations,
            "adjacency": adjacency,
        }

        self._graphs[knowledge_base_id] = graph
        self._persist_graph(knowledge_base_id, graph)

        stats = {
            "entity_count": len(entities),
            "relation_count": len(relations),
        }
        logger.info(
            "Built knowledge graph for kb_%s: %d entities, %d relations",
            knowledge_base_id, stats["entity_count"], stats["relation_count"],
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
        1. 从查询中识别实体
        2. 在图谱中查找匹配的实体节点
        3. 沿关系边进行多跳邻居扩展
        4. 收集关联的文档ID并排序

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回最相关的K个结果
            max_hops: 最大跳数

        Returns:
            检索结果列表
        """
        graph = self._graphs.get(knowledge_base_id)
        if graph is None:
            return []

        query_entities = self._extract_entities(query)
        query_entity_names = {e["name"] for e in query_entities}

        matched_entities = set()
        for name in query_entity_names:
            if name in graph["entities"]:
                matched_entities.add(name)

        expanded_entities = self._expand_neighbors(
            graph["adjacency"], matched_entities, max_hops
        )

        doc_scores: Dict[str, float] = {}
        entities_data = graph["entities"]
        for entity_name in expanded_entities:
            entity = entities_data.get(entity_name)
            if entity is None:
                continue
            hop_distance = 0 if entity_name in matched_entities else 1
            score = 1.0 / (1 + hop_distance)
            for doc_id in entity.get("doc_ids", []):
                doc_scores[doc_id] = doc_scores.get(doc_id, 0) + score

        sorted_results = sorted(doc_scores.items(), key=lambda x: x[1], reverse=True)[:top_k]

        return [
            {"id": doc_id, "score": score, "source": "knowledge_graph"}
            for doc_id, score in sorted_results
        ]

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

    def delete_graph(self, knowledge_base_id: str) -> None:
        self._graphs.pop(knowledge_base_id, None)
        file_path = os.path.join(self._persist_dir, f"kg_{knowledge_base_id}.json")
        if os.path.exists(file_path):
            os.remove(file_path)
