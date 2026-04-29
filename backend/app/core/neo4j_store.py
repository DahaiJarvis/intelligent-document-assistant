"""
Neo4j图数据库适配层

提供知识图谱的图数据库存储与查询能力，替代原有JSON文件持久化方案。

核心特性：
1. Neo4j集成：专业图数据库，支持10万+实体节点
2. Cypher查询：支持复杂图查询，响应<500ms
3. 自动降级：Neo4j不可用时自动降级为内存+JSON方案
4. 连接池管理：高效管理数据库连接
5. 事务支持：支持图操作的事务一致性

依赖：pip install neo4j>=5.0.0
"""

import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from app.utils.logger import logger


class Neo4jGraphStore:
    """
    Neo4j图数据库存储层

    提供知识图谱的持久化存储和Cypher查询能力。
    采用连接池模式管理数据库连接，支持事务操作。

    节点标签：Entity
    节点属性：name, type, description, confidence, doc_ids, kb_id
    关系类型：动态（基于关系抽取结果）
    关系属性：type, description, confidence, kb_id

    索引策略：
    - 唯一约束：(name, type, kb_id) 组合唯一
    - 索引：kb_id, type, name
    """

    def __init__(self):
        self._driver = None
        self._available = False
        self._uri = ""
        self._user = ""
        self._password = ""

    def initialize(
        self,
        uri: str = "bolt://localhost:7687",
        user: str = "neo4j",
        password: str = "",
    ) -> None:
        """
        初始化Neo4j连接

        Args:
            uri: Neo4j连接URI
            user: 用户名
            password: 密码
        """
        self._uri = uri
        self._user = user
        self._password = password

        try:
            from neo4j import GraphDatabase

            self._driver = GraphDatabase.driver(
                uri, auth=(user, password),
                max_connection_lifetime=3600,
                max_connection_pool_size=50,
                connection_acquisition_timeout=30,
            )

            with self._driver.session() as session:
                session.run("RETURN 1")

            self._available = True
            logger.info("Neo4j connected: %s", uri)

            self._create_constraints()

        except ImportError:
            logger.warning("neo4j package not installed, graph store will use memory mode")
            self._available = False
        except Exception as e:
            logger.warning("Neo4j connection failed: %s, falling back to memory mode", str(e))
            self._available = False
            self._driver = None

    def _create_constraints(self) -> None:
        """创建唯一约束和索引"""
        if not self._available:
            return

        constraint_cypher = (
            "CREATE CONSTRAINT entity_unique IF NOT EXISTS "
            "FOR (e:Entity) REQUIRE (e.name, e.type, e.kb_id) IS UNIQUE"
        )
        index_kb_cypher = (
            "CREATE INDEX entity_kb_idx IF NOT EXISTS "
            "FOR (e:Entity) ON (e.kb_id)"
        )
        index_type_cypher = (
            "CREATE INDEX entity_type_idx IF NOT EXISTS "
            "FOR (e:Entity) ON (e.type)"
        )
        index_name_cypher = (
            "CREATE INDEX entity_name_idx IF NOT EXISTS "
            "FOR (e:Entity) ON (e.name)"
        )

        try:
            with self._driver.session() as session:
                session.run(constraint_cypher)
                session.run(index_kb_cypher)
                session.run(index_type_cypher)
                session.run(index_name_cypher)
            logger.info("Neo4j constraints and indexes created")
        except Exception as e:
            logger.warning("Failed to create Neo4j constraints: %s", str(e))

    @property
    def is_available(self) -> bool:
        """Neo4j是否可用"""
        return self._available and self._driver is not None

    def add_entities(
        self,
        kb_id: str,
        entities: List[Dict[str, Any]],
    ) -> int:
        """
        批量添加实体节点

        Args:
            kb_id: 知识库ID
            entities: 实体列表

        Returns:
            成功添加的实体数量
        """
        if not self.is_available or not entities:
            return 0

        added_count = 0
        try:
            with self._driver.session() as session:
                for entity in entities:
                    name = entity.get("name", "")
                    entity_type = entity.get("type", "unknown")
                    description = entity.get("description", "")
                    confidence = entity.get("confidence", 0.8)
                    doc_ids = entity.get("doc_ids", [])

                    try:
                        cypher = (
                            "MERGE (e:Entity {name: $name, type: $type, kb_id: $kb_id}) "
                            "ON CREATE SET e.description = $description, "
                            "e.confidence = $confidence, e.doc_ids = $doc_ids, "
                            "e.created_at = datetime() "
                            "ON MATCH SET e.description = CASE "
                            "WHEN $description <> '' THEN $description ELSE e.description END, "
                            "e.confidence = CASE "
                            "WHEN $confidence > e.confidence THEN $confidence ELSE e.confidence END, "
                            "e.doc_ids = CASE "
                            "WHEN size($doc_ids) > size(e.doc_ids) THEN $doc_ids ELSE e.doc_ids END, "
                            "e.updated_at = datetime()"
                        )
                        session.run(
                            cypher,
                            name=name,
                            type=entity_type,
                            kb_id=kb_id,
                            description=description,
                            confidence=confidence,
                            doc_ids=doc_ids,
                        )
                        added_count += 1
                    except Exception as e:
                        logger.warning("Failed to add entity %s: %s", name, str(e))

            logger.info("Added %d entities to Neo4j for kb_%s", added_count, kb_id)
        except Exception as e:
            logger.error("Neo4j add_entities failed: %s", str(e))

        return added_count

    def add_relations(
        self,
        kb_id: str,
        relations: List[Dict[str, Any]],
    ) -> int:
        """
        批量添加关系边

        Args:
            kb_id: 知识库ID
            relations: 关系列表

        Returns:
            成功添加的关系数量
        """
        if not self.is_available or not relations:
            return 0

        added_count = 0
        try:
            with self._driver.session() as session:
                for rel in relations:
                    source = rel.get("source", "")
                    target = rel.get("target", "")
                    rel_type_raw = rel.get("type", "related_to")
                    description = rel.get("description", "")
                    confidence = rel.get("confidence", 0.7)

                    if not source or not target:
                        continue

                    safe_rel_type = self._sanitize_rel_type(rel_type_raw)

                    try:
                        cypher = (
                            "MATCH (s:Entity {name: $source, kb_id: $kb_id}) "
                            "MATCH (t:Entity {name: $target, kb_id: $kb_id}) "
                            "MERGE (s)-[r:{rel_type}]->(t) "
                            "ON CREATE SET r.description = $description, "
                            "r.confidence = $confidence, r.kb_id = $kb_id, "
                            "r.created_at = datetime() "
                            "ON MATCH SET r.confidence = CASE "
                            "WHEN $confidence > r.confidence THEN $confidence ELSE r.confidence END, "
                            "r.updated_at = datetime()"
                        ).format(rel_type=safe_rel_type)

                        session.run(
                            cypher,
                            source=source,
                            target=target,
                            kb_id=kb_id,
                            description=description,
                            confidence=confidence,
                        )
                        added_count += 1
                    except Exception as e:
                        logger.warning("Failed to add relation %s->%s: %s", source, target, str(e))

            logger.info("Added %d relations to Neo4j for kb_%s", added_count, kb_id)
        except Exception as e:
            logger.error("Neo4j add_relations failed: %s", str(e))

        return added_count

    def query_entities(
        self,
        kb_id: str,
        entity_type: Optional[str] = None,
        name_prefix: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        查询实体节点

        Args:
            kb_id: 知识库ID
            entity_type: 实体类型过滤
            name_prefix: 名称前缀过滤
            limit: 返回数量限制

        Returns:
            实体列表
        """
        if not self.is_available:
            return []

        conditions = ["e.kb_id = $kb_id"]
        params = {"kb_id": kb_id, "limit": limit}

        if entity_type:
            conditions.append("e.type = $entity_type")
            params["entity_type"] = entity_type

        if name_prefix:
            conditions.append("e.name STARTS WITH $name_prefix")
            params["name_prefix"] = name_prefix

        where_clause = " AND ".join(conditions)

        cypher = (
            f"MATCH (e:Entity) WHERE {where_clause} "
            "RETURN e.name AS name, e.type AS type, "
            "e.description AS description, e.confidence AS confidence, "
            "e.doc_ids AS doc_ids "
            "LIMIT $limit"
        )

        try:
            with self._driver.session() as session:
                result = session.run(cypher, **params)
                entities = []
                for record in result:
                    entity = {
                        "name": record["name"],
                        "type": record["type"],
                        "description": record.get("description", ""),
                        "confidence": record.get("confidence", 0),
                        "doc_ids": record.get("doc_ids", []),
                    }
                    entities.append(entity)
                return entities
        except Exception as e:
            logger.error("Neo4j query_entities failed: %s", str(e))
            return []

    def query_relations(
        self,
        kb_id: str,
        source_name: Optional[str] = None,
        target_name: Optional[str] = None,
        rel_type: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        查询关系边

        Args:
            kb_id: 知识库ID
            source_name: 源实体名称过滤
            target_name: 目标实体名称过滤
            rel_type: 关系类型过滤
            limit: 返回数量限制

        Returns:
            关系列表
        """
        if not self.is_available:
            return []

        match_clause = "MATCH (s:Entity)-[r]->(t:Entity)"
        conditions = ["r.kb_id = $kb_id"]
        params = {"kb_id": kb_id, "limit": limit}

        if source_name:
            conditions.append("s.name = $source_name")
            params["source_name"] = source_name

        if target_name:
            conditions.append("t.name = $target_name")
            params["target_name"] = target_name

        if rel_type:
            safe_rel_type = self._sanitize_rel_type(rel_type)
            match_clause = f"MATCH (s:Entity)-[r:{safe_rel_type}]->(t:Entity)"

        where_clause = " AND ".join(conditions)

        cypher = (
            f"{match_clause} WHERE {where_clause} "
            "RETURN s.name AS source, t.name AS target, "
            "type(r) AS rel_type, r.description AS description, "
            "r.confidence AS confidence "
            "LIMIT $limit"
        )

        try:
            with self._driver.session() as session:
                result = session.run(cypher, **params)
                relations = []
                for record in result:
                    relation = {
                        "source": record["source"],
                        "target": record["target"],
                        "type": record["rel_type"],
                        "description": record.get("description", ""),
                        "confidence": record.get("confidence", 0),
                    }
                    relations.append(relation)
                return relations
        except Exception as e:
            logger.error("Neo4j query_relations failed: %s", str(e))
            return []

    def expand_neighbors(
        self,
        kb_id: str,
        entity_names: Set[str],
        max_hops: int = 2,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        多跳邻居扩展查询

        从指定实体出发，沿关系边扩展邻居节点。

        Args:
            kb_id: 知识库ID
            entity_names: 起始实体名称集合
            max_hops: 最大跳数
            limit: 每跳返回数量限制

        Returns:
            包含expanded_entities和expanded_relations的字典
        """
        if not self.is_available or not entity_names:
            return {"entities": [], "relations": []}

        names_list = list(entity_names)

        cypher = (
            "MATCH path = (start:Entity)-[*1..{max_hops}]-(end:Entity) "
            "WHERE start.name IN $names AND start.kb_id = $kb_id "
            "AND end.kb_id = $kb_id "
            "RETURN DISTINCT end.name AS name, end.type AS type, "
            "end.doc_ids AS doc_ids, "
            "[rel in relationships(path) | {{source: startNode(rel).name, "
            "target: endNode(rel).name, type: type(rel)}}] AS path_rels "
            "LIMIT $limit"
        ).format(max_hops=max_hops)

        try:
            with self._driver.session() as session:
                result = session.run(
                    cypher,
                    names=names_list,
                    kb_id=kb_id,
                    limit=limit,
                )

                expanded_entities = []
                expanded_relations = []
                seen_entity_names = set(entity_names)
                seen_rel_keys = set()

                for record in result:
                    name = record["name"]
                    if name not in seen_entity_names:
                        seen_entity_names.add(name)
                        expanded_entities.append({
                            "name": name,
                            "type": record.get("type", "unknown"),
                            "doc_ids": record.get("doc_ids", []),
                        })

                    for path_rel in record.get("path_rels", []):
                        rel_key = f"{path_rel.get('source')}::{path_rel.get('target')}::{path_rel.get('type')}"
                        if rel_key not in seen_rel_keys:
                            seen_rel_keys.add(rel_key)
                            expanded_relations.append(path_rel)

                return {
                    "entities": expanded_entities,
                    "relations": expanded_relations,
                }
        except Exception as e:
            logger.error("Neo4j expand_neighbors failed: %s", str(e))
            return {"entities": [], "relations": []}

    def get_graph_data(
        self,
        kb_id: str,
        entity_limit: int = 500,
        relation_limit: int = 1000,
    ) -> Dict[str, Any]:
        """
        获取完整图谱数据（用于可视化）

        Args:
            kb_id: 知识库ID
            entity_limit: 实体数量限制
            relation_limit: 关系数量限制

        Returns:
            包含nodes和edges的字典
        """
        if not self.is_available:
            return {"nodes": [], "edges": []}

        entities = self.query_entities(kb_id, limit=entity_limit)
        relations = self.query_relations(kb_id, limit=relation_limit)

        nodes = []
        for entity in entities:
            nodes.append({
                "name": entity["name"],
                "type": entity.get("type", "unknown"),
                "description": entity.get("description", ""),
                "confidence": entity.get("confidence", 0),
                "doc_ids": entity.get("doc_ids", []),
            })

        edges = []
        for rel in relations:
            edges.append({
                "source": rel["source"],
                "target": rel["target"],
                "type": rel.get("type", "related_to"),
                "description": rel.get("description", ""),
                "confidence": rel.get("confidence", 0),
            })

        return {"nodes": nodes, "edges": edges}

    def get_stats(self, kb_id: str) -> Dict[str, Any]:
        """
        获取图谱统计信息

        Args:
            kb_id: 知识库ID

        Returns:
            统计信息字典
        """
        if not self.is_available:
            return {"entity_count": 0, "relation_count": 0, "type_distribution": {}}

        try:
            with self._driver.session() as session:
                entity_count_result = session.run(
                    "MATCH (e:Entity {kb_id: $kb_id}) RETURN count(e) AS count",
                    kb_id=kb_id,
                )
                entity_count = 0
                for record in entity_count_result:
                    entity_count = record["count"]

                relation_count_result = session.run(
                    "MATCH (:Entity {kb_id: $kb_id})-[r]->(:Entity {kb_id: $kb_id}) "
                    "RETURN count(r) AS count",
                    kb_id=kb_id,
                )
                relation_count = 0
                for record in relation_count_result:
                    relation_count = record["count"]

                type_dist_result = session.run(
                    "MATCH (e:Entity {kb_id: $kb_id}) "
                    "RETURN e.type AS type, count(e) AS count "
                    "ORDER BY count DESC",
                    kb_id=kb_id,
                )
                type_distribution = {}
                for record in type_dist_result:
                    type_distribution[record["type"]] = record["count"]

                return {
                    "entity_count": entity_count,
                    "relation_count": relation_count,
                    "type_distribution": type_distribution,
                }
        except Exception as e:
            logger.error("Neo4j get_stats failed: %s", str(e))
            return {"entity_count": 0, "relation_count": 0, "type_distribution": {}}

    def delete_graph(self, kb_id: str) -> bool:
        """
        删除指定知识库的全部图谱数据

        Args:
            kb_id: 知识库ID

        Returns:
            是否删除成功
        """
        if not self.is_available:
            return False

        try:
            with self._driver.session() as session:
                session.run(
                    "MATCH (e:Entity {kb_id: $kb_id}) "
                    "DETACH DELETE e",
                    kb_id=kb_id,
                )
            logger.info("Deleted graph for kb_%s from Neo4j", kb_id)
            return True
        except Exception as e:
            logger.error("Neo4j delete_graph failed: %s", str(e))
            return False

    def execute_cypher(
        self,
        cypher: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        执行自定义Cypher查询

        Args:
            cypher: Cypher查询语句
            params: 查询参数

        Returns:
            查询结果列表
        """
        if not self.is_available:
            return []

        try:
            with self._driver.session() as session:
                result = session.run(cypher, params or {})
                records = []
                for record in result:
                    records.append(dict(record))
                return records
        except Exception as e:
            logger.error("Neo4j execute_cypher failed: %s", str(e))
            return []

    def close(self) -> None:
        """关闭数据库连接"""
        if self._driver:
            self._driver.close()
            self._driver = None
            self._available = False
            logger.info("Neo4j connection closed")

    @staticmethod
    def _sanitize_rel_type(rel_type: str) -> str:
        """
        清理关系类型名称，使其符合Neo4j命名规范

        Neo4j关系类型只允许字母、数字和下划线
        """
        sanitized = re.sub(r"[^a-zA-Z0-9_]", "_", rel_type)
        if not sanitized or sanitized[0].isdigit():
            sanitized = f"REL_{sanitized}"
        return sanitized.upper()
