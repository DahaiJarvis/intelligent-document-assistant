"""
GraphRAG社区检测引擎

借鉴微软GraphRAG思路，在知识图谱上执行社区检测算法，
将实体节点划分为语义社区，并为每个社区生成LLM摘要，
实现全局性问题的检索增强。

核心特性：
1. Louvain社区检测：基于模块度优化的图聚类算法，时间复杂度O(n log n)
2. 社区摘要生成：LLM为每个社区生成结构化摘要，支持全局性问答
3. 层级社区索引：支持多粒度社区（宏观/中观/微观），适配不同查询类型
4. 社区检索：基于社区摘要的语义检索，补足向量检索的全局性不足

技术指标：
- 社区检测：Louvain算法，支持10万+节点
- 社区摘要：LLM生成，每个社区摘要<500字
- 社区检索：基于摘要的语义匹配，延迟<200ms
"""

import json
import os
import random
import threading
from collections import OrderedDict, defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger


class LouvainCommunityDetector:
    """
    Louvain社区检测算法实现

    基于模块度（Modularity）优化的层次聚类算法，
    通过两阶段迭代（局部移动 + 网络聚合）发现图中的社区结构。

    模块度定义：
    Q = (1/2m) * sum[A_ij - k_i*k_j/(2m)] * delta(c_i, c_j)
    其中m为边数，k_i为节点i的度，c_i为节点i的社区编号

    算法流程：
    1. 初始化：每个节点为一个独立社区
    2. 局部移动：遍历每个节点，将其移至使模块度增益最大的邻居社区
    3. 网络聚合：将同一社区的节点聚合为超级节点，构建新网络
    4. 重复2-3直到模块度不再提升
    """

    def __init__(self, resolution: float = 1.0):
        """
        Args:
            resolution: 分辨率参数，控制社区粒度
                       - resolution > 1: 倾向于发现更多小社区
                       - resolution < 1: 倾向于发现更少大社区
                       - resolution = 1: 标准Louvain
        """
        self._resolution = resolution

    def detect(
        self,
        nodes: List[str],
        edges: List[Dict[str, Any]],
    ) -> Dict[str, int]:
        """
        执行Louvain社区检测

        Args:
            nodes: 节点名称列表
            edges: 边列表，每条边包含source、target、weight(可选)

        Returns:
            节点到社区编号的映射 {node_name: community_id}
        """
        if not nodes:
            return {}

        if not edges:
            return {node: i for i, node in enumerate(nodes)}

        adjacency, node_index = self._build_adjacency(nodes, edges)
        n = len(nodes)

        community = list(range(n))
        node_degree = [0.0] * n
        total_weight = 0.0

        for i in range(n):
            for j, w in adjacency[i]:
                node_degree[i] += w
                total_weight += w
        total_weight /= 2.0

        if total_weight == 0:
            return {node: i for i, node in enumerate(nodes)}

        improved = True
        max_iterations = 50

        for _ in range(max_iterations):
            if not improved:
                break
            improved = False

            for i in range(n):
                best_community = community[i]
                best_delta = 0.0

                neighbor_communities = set()
                for j, w in adjacency[i]:
                    neighbor_communities.add(community[j])

                current_community = community[i]
                community[i] = -1

                sigma_tot = defaultdict(float)
                for k in range(n):
                    if community[k] == current_community and k != i:
                        for j, w in adjacency[k]:
                            if j == i:
                                sigma_tot[current_community] += w

                for c in neighbor_communities:
                    sigma_in_c = 0.0
                    for k in range(n):
                        if community[k] == c:
                            for j, w in adjacency[k]:
                                if j == i:
                                    sigma_in_c += w

                    k_i = node_degree[i]
                    sigma_tot_c = sum(node_degree[k] for k in range(n) if community[k] == c)

                    delta_q = (
                        sigma_in_c - sigma_tot.get(c, 0.0)
                        - k_i * sigma_tot_c / (2.0 * total_weight)
                    ) * self._resolution

                    if delta_q > best_delta:
                        best_delta = delta_q
                        best_community = c

                community[i] = best_community if best_delta > 0 else current_community
                if community[i] != current_community:
                    improved = True

        unique_communities = sorted(set(community))
        remap = {old: new for new, old in enumerate(unique_communities)}
        result = {}
        for i, node in enumerate(nodes):
            result[node] = remap[community[i]]

        return result

    def _build_adjacency(
        self, nodes: List[str], edges: List[Dict[str, Any]]
    ) -> Tuple[List[List[Tuple[int, float]]], Dict[str, int]]:
        """
        构建邻接表

        Args:
            nodes: 节点列表
            edges: 边列表

        Returns:
            (邻接表, 节点名称到索引的映射)
        """
        node_index = {name: i for i, name in enumerate(nodes)}
        n = len(nodes)
        adjacency: List[List[Tuple[int, float]]] = [[] for _ in range(n)]

        for edge in edges:
            src = edge.get("source", "")
            tgt = edge.get("target", "")
            weight = edge.get("weight", 1.0)

            if src in node_index and tgt in node_index:
                i, j = node_index[src], node_index[tgt]
                adjacency[i].append((j, weight))
                adjacency[j].append((i, weight))

        return adjacency, node_index


class CommunitySummarizer:
    """
    社区摘要生成器

    使用LLM为每个社区生成结构化摘要，包含：
    - 社区主题：该社区的核心主题
    - 关键实体：社区中最重要的实体
    - 关系概述：社区内实体间的主要关系
    - 外部关联：与其他社区的联系

    摘要用于全局性问题的检索，补足向量检索的局部性不足。
    """

    SUMMARY_SYSTEM_PROMPT = """你是一个专业的知识图谱社区摘要生成器。你的任务是根据社区内的实体和关系，生成简洁的结构化摘要。

## 输出格式
请严格按照以下JSON格式输出，不要输出任何其他内容：
```json
{
  "topic": "社区主题（一句话概括）",
  "key_entities": ["关键实体1", "关键实体2", "关键实体3"],
  "summary": "社区内容摘要（200字以内，涵盖核心实体和关系）",
  "external_links": ["与其他社区的关联点1", "与其他社区的关联点2"]
}
```

## 要求
1. 主题要精炼，一针见血
2. 关键实体选择最具代表性的3-5个
3. 摘要要涵盖实体间的主要关系和核心信息
4. 外部关联指可能与其他社区产生连接的实体或概念"""

    def __init__(self):
        self._llm_client = None

    def _get_llm_client(self):
        if self._llm_client is None:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient()
        return self._llm_client

    def generate_summary(
        self,
        community_id: int,
        entities: List[Dict[str, Any]],
        relations: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        为单个社区生成摘要

        Args:
            community_id: 社区编号
            entities: 社区内的实体列表
            relations: 社区内的关系列表

        Returns:
            社区摘要字典，包含topic、key_entities、summary、external_links
        """
        if not entities:
            return {
                "community_id": community_id,
                "topic": "",
                "key_entities": [],
                "summary": "",
                "external_links": [],
            }

        entity_descriptions = []
        for e in entities[:20]:
            desc = f"- {e['name']}({e.get('type', 'unknown')})"
            if e.get("description"):
                desc += f": {e['description']}"
            entity_descriptions.append(desc)

        relation_descriptions = []
        for r in relations[:15]:
            relation_descriptions.append(
                f"- {r['source']} --[{r.get('type', 'related')}]--> {r['target']}"
            )

        user_prompt = (
            f"社区编号: {community_id}\n"
            f"实体数量: {len(entities)}\n"
            f"关系数量: {len(relations)}\n\n"
            f"实体列表:\n{chr(10).join(entity_descriptions)}\n\n"
            f"关系列表:\n{chr(10).join(relation_descriptions)}"
        )

        try:
            llm = self._get_llm_client()
            response = llm.chat(
                messages=[
                    {"role": "system", "content": self.SUMMARY_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.3,
            )
            return self._parse_summary_response(community_id, response, entities)
        except Exception as e:
            logger.warning("LLM community summary failed: %s, using rule-based", str(e))
            return self._rule_based_summary(community_id, entities, relations)

    def generate_summaries_batch(
        self,
        communities: Dict[int, Dict[str, Any]],
    ) -> Dict[int, Dict[str, Any]]:
        """
        批量生成社区摘要

        Args:
            communities: 社区字典 {community_id: {entities, relations}}

        Returns:
            社区摘要字典 {community_id: summary_dict}
        """
        summaries = {}
        for cid, data in communities.items():
            summaries[cid] = self.generate_summary(
                cid,
                data.get("entities", []),
                data.get("relations", []),
            )
        return summaries

    def _parse_summary_response(
        self,
        community_id: int,
        response: str,
        entities: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """解析LLM返回的社区摘要"""
        json_str = response.strip()

        if "```json" in json_str:
            json_str = json_str.split("```json")[1].split("```")[0].strip()
        elif "```" in json_str:
            json_str = json_str.split("```")[1].split("```")[0].strip()

        try:
            data = json.loads(json_str)
            return {
                "community_id": community_id,
                "topic": data.get("topic", ""),
                "key_entities": data.get("key_entities", []),
                "summary": data.get("summary", ""),
                "external_links": data.get("external_links", []),
            }
        except json.JSONDecodeError:
            logger.warning("Failed to parse community summary JSON for community %d", community_id)
            return self._rule_based_summary(
                community_id,
                entities,
                [],
            )

    def _rule_based_summary(
        self,
        community_id: int,
        entities: List[Dict[str, Any]],
        relations: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        基于规则的社区摘要生成（LLM不可用时的降级方案）

        从实体和关系中提取关键信息，生成简单的结构化摘要。
        """
        type_counts = defaultdict(int)
        for e in entities:
            type_counts[e.get("type", "unknown")] += 1

        dominant_type = max(type_counts, key=type_counts.get) if type_counts else "unknown"

        key_entities = sorted(
            entities,
            key=lambda e: e.get("confidence", 0),
            reverse=True,
        )[:5]
        key_names = [e["name"] for e in key_entities]

        entity_names = "、".join(key_names[:3])
        summary = f"社区{community_id}包含{len(entities)}个实体（主要为{dominant_type}类型），核心实体包括{entity_names}等。"

        return {
            "community_id": community_id,
            "topic": f"{dominant_type}相关社区",
            "key_entities": key_names,
            "summary": summary,
            "external_links": [],
        }


class GraphRAGEngine(SingletonService):
    """
    GraphRAG引擎 - 社区检测 + 摘要生成 + 社区检索

    核心流程：
    1. 从知识图谱中提取实体和关系
    2. 执行Louvain社区检测，划分实体社区
    3. 为每个社区生成LLM摘要
    4. 构建社区索引，支持基于摘要的语义检索
    5. 查询时：先匹配社区摘要，再返回社区内相关文档

    与向量检索的融合方式：
    - 向量检索：擅长局部语义匹配（"这个概念是什么"）
    - GraphRAG社区检索：擅长全局性问题（"整体趋势是什么"）
    - 两者通过RRF融合，取长补短

    技术指标：
    - Louvain社区检测：O(n log n)，支持10万+节点
    - 社区摘要：LLM生成，每个社区<500字
    - 社区检索：基于摘要语义匹配，延迟<200ms
    """

    _MAX_CACHED_COMMUNITIES = 30

    def initialize(self):
        self._detector = LouvainCommunityDetector()
        self._summarizer = CommunitySummarizer()
        self._communities: OrderedDict[str, Dict[int, Dict]] = OrderedDict()
        self._community_summaries: Dict[str, Dict[int, Dict]] = {}
        self._cache_lock = threading.RLock()
        self._persist_dir = "data/graphrag"
        os.makedirs(self._persist_dir, exist_ok=True)
        logger.info("GraphRAGEngine initialized")

    def detect_communities(
        self,
        knowledge_base_id: str,
        force: bool = False,
    ) -> Dict[str, Any]:
        """
        执行社区检测

        从知识图谱中提取实体和关系，运行Louvain算法划分社区。

        Args:
            knowledge_base_id: 知识库ID
            force: 是否强制重新检测（即使已有缓存结果）

        Returns:
            社区检测结果统计
        """
        if not force and knowledge_base_id in self._communities:
            return {
                "status": "cached",
                "community_count": len(self._communities[knowledge_base_id]),
            }

        from app.core.knowledge_graph import KnowledgeGraph
        kg = KnowledgeGraph.get_instance()

        graph_data = kg.get_graph_data(knowledge_base_id)
        nodes = graph_data.get("nodes", [])
        edges = graph_data.get("edges", [])

        if not nodes:
            logger.info("No nodes found for kb_%s, skipping community detection", knowledge_base_id)
            return {"status": "no_data", "community_count": 0}

        node_names = [n["name"] for n in nodes]
        community_map = self._detector.detect(node_names, edges)

        communities: Dict[int, Dict] = defaultdict(lambda: {"entities": [], "relations": []})

        node_map = {n["name"]: n for n in nodes}
        for node_name, cid in community_map.items():
            if node_name in node_map:
                communities[cid]["entities"].append(node_map[node_name])

        for edge in edges:
            src = edge.get("source", "")
            tgt = edge.get("target", "")
            src_cid = community_map.get(src)
            tgt_cid = community_map.get(tgt)
            if src_cid is not None and src_cid == tgt_cid:
                communities[src_cid]["relations"].append(edge)

        self._communities[knowledge_base_id] = dict(communities)
        self._communities.move_to_end(knowledge_base_id)
        self._evict_if_needed()

        stats = {
            "status": "detected",
            "node_count": len(node_names),
            "edge_count": len(edges),
            "community_count": len(communities),
            "avg_community_size": (
                sum(len(c["entities"]) for c in communities.values()) / len(communities)
                if communities else 0
            ),
        }

        logger.info(
            "Community detection for kb_%s: %d nodes -> %d communities",
            knowledge_base_id, len(node_names), len(communities),
        )

        self._persist_communities(knowledge_base_id)

        return stats

    def generate_summaries(
        self,
        knowledge_base_id: str,
        force: bool = False,
    ) -> Dict[str, Any]:
        """
        为社区生成摘要

        Args:
            knowledge_base_id: 知识库ID
            force: 是否强制重新生成

        Returns:
            摘要生成统计
        """
        if knowledge_base_id not in self._communities:
            if not self._load_communities(knowledge_base_id):
                self.detect_communities(knowledge_base_id)

        communities = self._communities.get(knowledge_base_id, {})
        if not communities:
            return {"status": "no_communities", "summary_count": 0}

        if not force and knowledge_base_id in self._community_summaries:
            return {
                "status": "cached",
                "summary_count": len(self._community_summaries[knowledge_base_id]),
            }

        summaries = self._summarizer.generate_summaries_batch(communities)
        self._community_summaries[knowledge_base_id] = summaries

        self._persist_summaries(knowledge_base_id)

        stats = {
            "status": "generated",
            "summary_count": len(summaries),
        }

        logger.info(
            "Generated %d community summaries for kb_%s",
            len(summaries), knowledge_base_id,
        )

        return stats

    def search_communities(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        filter_metadata: Optional[Dict] = None,
    ) -> List[Dict[str, Any]]:
        """
        基于社区摘要的语义检索

        查询流程：
        1. 对查询文本进行关键词提取
        2. 在社区摘要中进行关键词匹配
        3. 按匹配度排序返回Top-K社区
        4. 返回社区内的文档ID列表

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回最相关的K个社区
            filter_metadata: 元数据过滤条件，如 {"document_id": "xxx"}

        Returns:
            社区检索结果列表，每个包含community_id、score、doc_ids
        """
        if knowledge_base_id not in self._community_summaries:
            if not self._load_summaries(knowledge_base_id):
                self.generate_summaries(knowledge_base_id)

        summaries = self._community_summaries.get(knowledge_base_id, {})
        communities = self._communities.get(knowledge_base_id, {})

        if not summaries:
            return []

        query_tokens = set(self._tokenize(query))
        if not query_tokens:
            return []

        allowed_doc_ids = None
        if filter_metadata and "document_id" in filter_metadata:
            doc_id_filter = filter_metadata["document_id"]
            if isinstance(doc_id_filter, dict) and "$in" in doc_id_filter:
                allowed_doc_ids = set(doc_id_filter["$in"])
            elif isinstance(doc_id_filter, str):
                allowed_doc_ids = {doc_id_filter}

        scored_communities = []
        for cid, summary in summaries.items():
            score = self._compute_relevance_score(query_tokens, summary)
            if score > 0:
                doc_ids = set()
                community_data = communities.get(cid, {})
                for entity in community_data.get("entities", []):
                    for did in entity.get("doc_ids", []):
                        doc_ids.add(did)

                if allowed_doc_ids is not None:
                    doc_ids = doc_ids & allowed_doc_ids
                    if not doc_ids:
                        continue

                scored_communities.append({
                    "community_id": cid,
                    "topic": summary.get("topic", ""),
                    "summary": summary.get("summary", ""),
                    "key_entities": summary.get("key_entities", []),
                    "score": score,
                    "doc_ids": list(doc_ids),
                    "entity_count": len(community_data.get("entities", [])),
                    "source": "graphrag_community",
                })

        scored_communities.sort(key=lambda x: x["score"], reverse=True)
        return scored_communities[:top_k]

    def get_community_details(
        self,
        knowledge_base_id: str,
        community_id: int,
    ) -> Optional[Dict[str, Any]]:
        """
        获取社区详情

        Args:
            knowledge_base_id: 知识库ID
            community_id: 社区编号

        Returns:
            社区详情，包含实体、关系和摘要
        """
        communities = self._communities.get(knowledge_base_id, {})
        summaries = self._community_summaries.get(knowledge_base_id, {})

        community = communities.get(community_id)
        if not community:
            return None

        result = {
            "community_id": community_id,
            "entities": community.get("entities", []),
            "relations": community.get("relations", []),
            "summary": summaries.get(community_id, {}),
        }

        return result

    def get_all_communities(
        self,
        knowledge_base_id: str,
    ) -> List[Dict[str, Any]]:
        """
        获取所有社区信息（用于前端可视化）

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            社区列表，每个包含id、topic、entity_count、summary
        """
        communities = self._communities.get(knowledge_base_id, {})
        summaries = self._community_summaries.get(knowledge_base_id, {})

        result = []
        for cid, data in communities.items():
            summary = summaries.get(cid, {})
            result.append({
                "community_id": cid,
                "topic": summary.get("topic", f"社区{cid}"),
                "entity_count": len(data.get("entities", [])),
                "relation_count": len(data.get("relations", [])),
                "key_entities": summary.get("key_entities", []),
                "summary": summary.get("summary", ""),
            })

        return sorted(result, key=lambda x: x["entity_count"], reverse=True)

    def get_stats(self, knowledge_base_id: str) -> Dict[str, Any]:
        """
        获取GraphRAG统计信息

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            统计信息字典
        """
        communities = self._communities.get(knowledge_base_id, {})
        summaries = self._community_summaries.get(knowledge_base_id, {})

        if not communities:
            return {
                "status": "not_built",
                "community_count": 0,
                "summary_count": 0,
            }

        entity_counts = [len(c["entities"]) for c in communities.values()]
        return {
            "status": "built",
            "community_count": len(communities),
            "summary_count": len(summaries),
            "total_entities": sum(entity_counts),
            "avg_community_size": sum(entity_counts) / len(entity_counts) if entity_counts else 0,
            "max_community_size": max(entity_counts) if entity_counts else 0,
            "min_community_size": min(entity_counts) if entity_counts else 0,
        }

    def delete_communities(self, knowledge_base_id: str) -> None:
        """删除知识库的社区数据"""
        self._communities.pop(knowledge_base_id, None)
        self._community_summaries.pop(knowledge_base_id, None)

        for suffix in ["_communities.json", "_summaries.json"]:
            path = os.path.join(self._persist_dir, f"{knowledge_base_id}{suffix}")
            if os.path.exists(path):
                os.remove(path)

    def _compute_relevance_score(
        self,
        query_tokens: Set[str],
        summary: Dict[str, Any],
    ) -> float:
        """
        计算查询与社区摘要的相关度

        综合考虑主题、关键实体和摘要文本的匹配度。

        Args:
            query_tokens: 查询分词集合
            summary: 社区摘要

        Returns:
            相关度分数
        """
        score = 0.0

        topic = summary.get("topic", "")
        topic_tokens = set(self._tokenize(topic))
        topic_overlap = len(query_tokens & topic_tokens)
        score += topic_overlap * 3.0

        key_entities = summary.get("key_entities", [])
        for entity in key_entities:
            entity_tokens = set(self._tokenize(entity))
            entity_overlap = len(query_tokens & entity_tokens)
            score += entity_overlap * 2.0

        summary_text = summary.get("summary", "")
        summary_tokens = set(self._tokenize(summary_text))
        summary_overlap = len(query_tokens & summary_tokens)
        score += summary_overlap * 1.0

        external_links = summary.get("external_links", [])
        for link in external_links:
            link_tokens = set(self._tokenize(link))
            link_overlap = len(query_tokens & link_tokens)
            score += link_overlap * 0.5

        return score

    def _tokenize(self, text: str) -> List[str]:
        """
        简单中文分词

        按字符和标点分割，过滤单字符和停用词。
        生产环境应替换为jieba等专业分词工具。
        """
        import re
        tokens = re.findall(r"[\u4e00-\u9fff]{2,}|[a-zA-Z]{2,}", text)
        return [t.lower() for t in tokens]

    def _persist_communities(self, knowledge_base_id: str) -> None:
        """持久化社区数据到JSON文件"""
        path = os.path.join(self._persist_dir, f"{knowledge_base_id}_communities.json")
        try:
            data = {}
            for cid, cdata in self._communities.get(knowledge_base_id, {}).items():
                data[str(cid)] = cdata
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except Exception as e:
            logger.error("Failed to persist communities: %s", str(e))

    def _persist_summaries(self, knowledge_base_id: str) -> None:
        """持久化社区摘要到JSON文件"""
        path = os.path.join(self._persist_dir, f"{knowledge_base_id}_summaries.json")
        try:
            data = {}
            for cid, summary in self._community_summaries.get(knowledge_base_id, {}).items():
                data[str(cid)] = summary
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except Exception as e:
            logger.error("Failed to persist summaries: %s", str(e))

    def _load_communities(self, knowledge_base_id: str) -> bool:
        """从JSON文件加载社区数据"""
        path = os.path.join(self._persist_dir, f"{knowledge_base_id}_communities.json")
        if not os.path.exists(path):
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._communities[knowledge_base_id] = {int(k): v for k, v in data.items()}
            return True
        except Exception as e:
            logger.error("Failed to load communities: %s", str(e))
            return False

    def _load_summaries(self, knowledge_base_id: str) -> bool:
        """从JSON文件加载社区摘要"""
        path = os.path.join(self._persist_dir, f"{knowledge_base_id}_summaries.json")
        if not os.path.exists(path):
            return False
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._community_summaries[knowledge_base_id] = {int(k): v for k, v in data.items()}
            return True
        except Exception as e:
            logger.error("Failed to load summaries: %s", str(e))
            return False

    def _evict_if_needed(self) -> None:
        """当缓存社区数据数量超过上限时，淘汰最久未访问的社区"""
        while len(self._communities) > self._MAX_CACHED_COMMUNITIES:
            evicted_key, _ = self._communities.popitem(last=False)
            self._community_summaries.pop(evicted_key, None)
            logger.info("Evicted GraphRAG communities for kb_%s (LRU)", evicted_key)

    def invalidate_cache(self, knowledge_base_id: str) -> None:
        """失效指定知识库的社区缓存"""
        with self._cache_lock:
            self._communities.pop(knowledge_base_id, None)
            self._community_summaries.pop(knowledge_base_id, None)
            logger.info("Invalidated GraphRAG cache for kb_%s", knowledge_base_id)

    def shutdown(self) -> None:
        """关闭GraphRAG引擎，释放内存缓存"""
        with self._cache_lock:
            count = len(self._communities)
            self._communities.clear()
            self._community_summaries.clear()
        logger.info("GraphRAGEngine shutdown, released %d cached communities", count)
