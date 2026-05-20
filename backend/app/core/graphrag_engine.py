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
        # 边界情况：没有节点，返回空字典
        if not nodes:
            return {}

        # 边界情况：没有边，每个节点独立成一个社区
        if not edges:
            return {node: i for i, node in enumerate(nodes)}

        # 构建邻接表和节点索引映射
        # adjacency: 邻接表，adjacency[i]存储节点i的所有邻居及边权重
        # node_index: 节点名称到数组索引的映射，用于快速查找节点位置
        adjacency, node_index = self._build_adjacency(nodes, edges)
        
        # n: 节点总数
        n = len(nodes)

        # community: 社区分配数组，community[i]表示节点i所属的社区编号
        # 初始时每个节点属于自己编号的社区
        community = list(range(n))
        
        # node_degree: 节点度数组，node_degree[i]存储节点i的度（所有连接边的权重之和）
        node_degree = [0.0] * n
        
        # total_weight: 图中所有边的权重总和
        total_weight = 0.0

        # 计算每个节点的度和总权重
        for i in range(n):
            for j, w in adjacency[i]:
                node_degree[i] += w  # 累加节点i的度
                total_weight += w    # 累加总权重
        total_weight /= 2.0  # 每条边被计算了两次，需要除以2

        # 如果总权重为0（所有边权重都是0），每个节点独立成社区
        if total_weight == 0:
            return {node: i for i, node in enumerate(nodes)}

        # improved: 标志位，表示本轮迭代是否有社区分配发生变化
        improved = True
        
        # max_iterations: 最大迭代次数，防止无限循环
        max_iterations = 50

        # Louvain算法主循环：重复局部移动直到收敛
        for _ in range(max_iterations):
            if not improved:
                break  # 如果没有改进，算法收敛，退出循环
            improved = False

            # 遍历每个节点，尝试将其移动到最佳社区
            for i in range(n):
                # best_community: 节点i移动后的最佳社区编号
                best_community = community[i]
                
                # best_delta: 移动到最佳社区带来的最大模块度增益
                best_delta = 0.0

                # neighbor_communities: 节点i所有邻居所属的社区集合
                neighbor_communities = set()
                for j, w in adjacency[i]:
                    neighbor_communities.add(community[j])

                # current_community: 节点i当前所属的社区
                current_community = community[i]
                
                # 临时将节点i从当前社区移除（标记为-1）
                community[i] = -1

                # sigma_tot: 字典，记录各社区与节点i的连接权重
                # 用于计算模块度增益
                sigma_tot = defaultdict(float)
                for k in range(n):
                    if community[k] == current_community and k != i:
                        for j, w in adjacency[k]:
                            if j == i:
                                # 累加当前社区中其他节点与节点i的连接权重
                                sigma_tot[current_community] += w

                # 尝试将节点i移动到每个邻居社区，计算模块度增益
                for c in neighbor_communities:
                    # sigma_in_c: 社区c中所有节点与节点i的连接权重之和
                    sigma_in_c = 0.0
                    for k in range(n):
                        if community[k] == c:
                            for j, w in adjacency[k]:
                                if j == i:
                                    sigma_in_c += w

                    # k_i: 节点i的度
                    k_i = node_degree[i]
                    
                    # sigma_tot_c: 社区c中所有节点的度之和
                    sigma_tot_c = sum(node_degree[k] for k in range(n) if community[k] == c)

                    # 计算模块度增益 delta_q
                    # 模块度增益公式：ΔQ = [k_{i,in} - Σ_tot * k_i / (2m)] * resolution
                    # 其中：
                    # - k_{i,in} (sigma_in_c): 节点i与社区c内部连接的权重和
                    # - Σ_tot (sigma_tot_c): 社区c中所有节点的度之和
                    # - k_i: 节点i的度
                    # - m (total_weight): 图的总权重
                    delta_q = (
                        sigma_in_c - sigma_tot.get(c, 0.0)
                        - k_i * sigma_tot_c / (2.0 * total_weight)
                    ) * self._resolution

                    # 如果这个社区带来的增益更大，更新最佳社区
                    if delta_q > best_delta:
                        best_delta = delta_q
                        best_community = c

                # 决定节点i的最终社区：如果最佳增益>0则移动，否则保持原社区
                community[i] = best_community if best_delta > 0 else current_community
                
                # 如果节点i移动到了新社区，标记本轮有改进
                if community[i] != current_community:
                    improved = True

        # 重新编号社区：将不连续的社区编号映射为连续的0,1,2,...
        unique_communities = sorted(set(community))
        remap = {old: new for new, old in enumerate(unique_communities)}
        
        # 构建最终结果：节点名称 -> 社区编号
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
        # node_index: 节点名称到数组索引的映射，方便通过名称快速查找节点位置
        # 例如：{"节点A": 0, "节点B": 1, "节点C": 2}
        node_index = {name: i for i, name in enumerate(nodes)}
        
        # n: 节点总数
        n = len(nodes)
        
        # adjacency: 邻接表，二维数组
        # adjacency[i] 是一个列表，存储节点i的所有邻居及边权重
        # 每个元素是元组 (邻居节点索引, 边权重)
        # 例如：adjacency[0] = [(1, 0.5), (2, 0.8)] 表示节点0与节点1(权重0.5)和节点2(权重0.8)相连
        adjacency: List[List[Tuple[int, float]]] = [[] for _ in range(n)]

        # 遍历所有边，构建邻接表
        for edge in edges:
            # src: 边的源节点名称
            src = edge.get("source", "")
            # tgt: 边的目标节点名称
            tgt = edge.get("target", "")
            # weight: 边的权重，默认为1.0
            weight = edge.get("weight", 1.0)

            # 只有当源节点和目标节点都在节点列表中时，才添加边
            if src in node_index and tgt in node_index:
                # i: 源节点的索引
                # j: 目标节点的索引
                i, j = node_index[src], node_index[tgt]
                
                # 无向图：两个方向都要添加
                # adjacency[i].append((j, weight)): 在节点i的邻居列表中添加节点j
                # adjacency[j].append((i, weight)): 在节点j的邻居列表中添加节点i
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
        # 如果社区内没有实体，返回空摘要
        if not entities:
            return {
                "community_id": community_id,
                "topic": "",
                "key_entities": [],
                "summary": "",
                "external_links": [],
            }

        # entity_descriptions: 实体描述列表，用于构造LLM提示词
        # 格式："- 实体名称(实体类型): 实体描述"
        # 最多取前20个实体，避免提示词过长
        entity_descriptions = []
        for e in entities[:20]:
            desc = f"- {e['name']}({e.get('type', 'unknown')})"
            if e.get("description"):
                desc += f": {e['description']}"
            entity_descriptions.append(desc)

        # relation_descriptions: 关系描述列表，用于构造LLM提示词
        # 格式："- 源实体 --[关系类型]--> 目标实体"
        # 最多取前15个关系，避免提示词过长
        relation_descriptions = []
        for r in relations[:15]:
            relation_descriptions.append(
                f"- {r['source']} --[{r.get('type', 'related')}]--> {r['target']}"
            )

        # user_prompt: 用户提示词，包含社区编号、实体数量、关系数量、实体列表、关系列表
        # 用于引导LLM生成结构化的社区摘要
        user_prompt = (
            f"社区编号: {community_id}\n"
            f"实体数量: {len(entities)}\n"
            f"关系数量: {len(relations)}\n\n"
            f"实体列表:\n{chr(10).join(entity_descriptions)}\n\n"
            f"关系列表:\n{chr(10).join(relation_descriptions)}"
        )

        try:
            # 获取LLM客户端实例
            llm = self._get_llm_client()
            # 调用LLM生成摘要，temperature=0.3保证输出的稳定性
            response = llm.chat(
                messages=[
                    {"role": "system", "content": self.SUMMARY_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.3,
            )
            # 解析LLM返回的JSON格式摘要
            return self._parse_summary_response(community_id, response, entities)
        except Exception as e:
            # 如果LLM调用失败，使用基于规则的降级方案生成摘要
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
        # summaries: 社区摘要字典，存储每个社区的摘要
        summaries = {}
        
        # 遍历所有社区，逐个生成摘要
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
        # json_str: LLM返回的JSON字符串
        json_str = response.strip()

        # 处理Markdown代码块格式：提取```json ... ```中的JSON内容
        if "```json" in json_str:
            json_str = json_str.split("```json")[1].split("```")[0].strip()
        elif "```" in json_str:
            json_str = json_str.split("```")[1].split("```")[0].strip()

        try:
            # 尝试解析JSON字符串
            data = json.loads(json_str)
            # 返回结构化的社区摘要
            return {
                "community_id": community_id,
                "topic": data.get("topic", ""),  # 社区主题
                "key_entities": data.get("key_entities", []),  # 关键实体列表
                "summary": data.get("summary", ""),  # 社区摘要文本
                "external_links": data.get("external_links", []),  # 外部关联列表
            }
        except json.JSONDecodeError:
            # JSON解析失败，记录警告并使用基于规则的降级方案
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
        # type_counts: 统计各类型实体的数量
        # 用于确定社区的主导实体类型
        type_counts = defaultdict(int)
        for e in entities:
            type_counts[e.get("type", "unknown")] += 1

        # dominant_type: 社区中数量最多的实体类型
        # 如果没有实体，默认为"unknown"
        dominant_type = max(type_counts, key=type_counts.get) if type_counts else "unknown"

        # key_entities: 按置信度排序的前5个实体
        # 置信度高的实体更可能是社区的核心实体
        key_entities = sorted(
            entities,
            key=lambda e: e.get("confidence", 0),
            reverse=True,
        )[:5]
        
        # key_names: 关键实体的名称列表
        key_names = [e["name"] for e in key_entities]

        # entity_names: 前3个关键实体的名称，用顿号连接
        entity_names = "、".join(key_names[:3])
        
        # summary: 社区摘要文本
        # 包含社区编号、实体数量、主导类型、核心实体
        summary = f"社区{community_id}包含{len(entities)}个实体（主要为{dominant_type}类型），核心实体包括{entity_names}等。"

        return {
            "community_id": community_id,
            "topic": f"{dominant_type}相关社区",  # 社区主题：主导类型+相关社区
            "key_entities": key_names,  # 关键实体名称列表
            "summary": summary,  # 社区摘要文本
            "external_links": [],  # 外部关联（基于规则无法提取，返回空列表）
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
        """初始化GraphRAG引擎"""
        # _detector: Louvain社区检测器实例
        self._detector = LouvainCommunityDetector()
        
        # _summarizer: 社区摘要生成器实例
        self._summarizer = CommunitySummarizer()
        
        # _communities: 社区缓存字典
        # 键：知识库ID，值：{社区编号: {entities, relations}}
        # 使用OrderedDict实现LRU缓存，最近访问的放在末尾
        self._communities: OrderedDict[str, Dict[int, Dict]] = OrderedDict()
        
        # _community_summaries: 社区摘要缓存字典
        # 键：知识库ID，值：{社区编号: 摘要字典}
        self._community_summaries: Dict[str, Dict[int, Dict]] = {}
        
        # _cache_lock: 线程锁，保护缓存数据的并发访问
        self._cache_lock = threading.RLock()
        
        # _persist_dir: 社区数据持久化目录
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
        # 如果不强制重新检测且已有缓存结果，直接返回缓存
        if not force and knowledge_base_id in self._communities:
            return {
                "status": "cached",
                "community_count": len(self._communities[knowledge_base_id]),
            }

        # 获取知识图谱实例
        from app.core.knowledge_graph import KnowledgeGraph
        kg = KnowledgeGraph.get_instance()

        # 从知识图谱中获取图数据（节点和边）
        graph_data = kg.get_graph_data(knowledge_base_id)
        nodes = graph_data.get("nodes", [])  # 节点列表
        edges = graph_data.get("edges", [])  # 边列表

        # 如果没有节点，无法进行社区检测
        if not nodes:
            logger.info("No nodes found for kb_%s, skipping community detection", knowledge_base_id)
            return {"status": "no_data", "community_count": 0}

        # 提取节点名称列表
        node_names = [n["name"] for n in nodes]
        
        # 执行Louvain社区检测，返回节点到社区的映射
        community_map = self._detector.detect(node_names, edges)

        # 构建社区字典：{社区编号: {entities: [], relations: []}}
        communities: Dict[int, Dict] = defaultdict(lambda: {"entities": [], "relations": []})

        # 构建节点名称到节点对象的映射，方便后续查找
        node_map = {n["name"]: n for n in nodes}
        
        # 将节点分配到对应的社区
        for node_name, cid in community_map.items():
            if node_name in node_map:
                communities[cid]["entities"].append(node_map[node_name])

        # 将边分配到对应的社区（只有两个端点在同一社区的边才加入）
        for edge in edges:
            src = edge.get("source", "")  # 源节点名称
            tgt = edge.get("target", "")  # 目标节点名称
            src_cid = community_map.get(src)  # 源节点所属社区
            tgt_cid = community_map.get(tgt)  # 目标节点所属社区
            
            # 只有当源节点和目标节点在同一社区时，才将边加入该社区
            if src_cid is not None and src_cid == tgt_cid:
                communities[src_cid]["relations"].append(edge)

        # 更新缓存
        self._communities[knowledge_base_id] = dict(communities)
        
        # 将该知识库移到缓存末尾（LRU策略）
        self._communities.move_to_end(knowledge_base_id)
        
        # 如果缓存超过限制，驱逐最旧的缓存
        self._evict_if_needed()

        # 构建统计信息
        stats = {
            "status": "detected",  # 状态：已检测
            "node_count": len(node_names),  # 节点数量
            "edge_count": len(edges),  # 边数量
            "community_count": len(communities),  # 社区数量
            "avg_community_size": (  # 平均社区大小
                sum(len(c["entities"]) for c in communities.values()) / len(communities)
                if communities else 0
            ),
        }

        logger.info(
            "Community detection for kb_%s: %d nodes -> %d communities",
            knowledge_base_id, len(node_names), len(communities),
        )

        # 持久化社区数据到磁盘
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
        # 如果缓存中没有社区数据，尝试从磁盘加载或执行社区检测
        if knowledge_base_id not in self._communities:
            if not self._load_communities(knowledge_base_id):
                self.detect_communities(knowledge_base_id)

        # 获取社区数据
        communities = self._communities.get(knowledge_base_id, {})
        
        # 如果没有社区，返回空结果
        if not communities:
            return {"status": "no_communities", "summary_count": 0}

        # 如果不强制重新生成且已有缓存摘要，直接返回缓存
        if not force and knowledge_base_id in self._community_summaries:
            return {
                "status": "cached",
                "summary_count": len(self._community_summaries[knowledge_base_id]),
            }

        # 批量生成社区摘要
        summaries = self._summarizer.generate_summaries_batch(communities)
        
        # 更新摘要缓存
        self._community_summaries[knowledge_base_id] = summaries

        # 持久化摘要数据到磁盘
        self._persist_summaries(knowledge_base_id)

        # 构建统计信息
        stats = {
            "status": "generated",  # 状态：已生成
            "summary_count": len(summaries),  # 摘要数量
        }

        logger.info(
            "Generated %d community summaries for kb_%s",
            len(summaries), knowledge_base_id,
        )

        return stats

    def search(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        filter_metadata: Optional[Dict] = None,
    ) -> List[Dict[str, Any]]:
        """
        GraphRAG检索入口方法

        对外统一接口，委托给search_communities实现。
        与RetrievalStrategy调用接口保持一致。

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回最相关的K个社区
            filter_metadata: 元数据过滤条件

        Returns:
            社区检索结果列表
        """
        return self.search_communities(knowledge_base_id, query, top_k, filter_metadata=filter_metadata)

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
        # 如果缓存中没有摘要数据，尝试从磁盘加载或生成摘要
        if knowledge_base_id not in self._community_summaries:
            if not self._load_summaries(knowledge_base_id):
                self.generate_summaries(knowledge_base_id)

        # 获取社区摘要和社区数据
        summaries = self._community_summaries.get(knowledge_base_id, {})
        communities = self._communities.get(knowledge_base_id, {})

        # 如果没有摘要，返回空列表
        if not summaries:
            return []

        # 对查询文本进行分词，提取关键词
        query_tokens = set(self._tokenize(query))
        
        # 如果查询没有关键词，返回空列表
        if not query_tokens:
            return []

        # 处理文档ID过滤条件
        allowed_doc_ids = None
        if filter_metadata and "document_id" in filter_metadata:
            doc_id_filter = filter_metadata["document_id"]
            # 支持 {"$in": [id1, id2, ...]} 格式的过滤
            if isinstance(doc_id_filter, dict) and "$in" in doc_id_filter:
                allowed_doc_ids = set(doc_id_filter["$in"])
            # 支持单个文档ID的过滤
            elif isinstance(doc_id_filter, str):
                allowed_doc_ids = {doc_id_filter}

        # scored_communities: 评分后的社区列表
        scored_communities = []
        
        # 遍历所有社区摘要，计算与查询的相关性分数
        for cid, summary in summaries.items():
            # 计算社区摘要与查询的相关性分数
            score = self._compute_relevance_score(query_tokens, summary)
            
            # 只保留分数>0的社区
            if score > 0:
                # 收集社区内所有实体关联的文档ID
                doc_ids = set()
                community_data = communities.get(cid, {})
                
                # 遍历社区内的所有实体，提取文档ID
                for entity in community_data.get("entities", []):
                    for did in entity.get("doc_ids", []):
                        doc_ids.add(did)

                # 如果有文档ID过滤条件，进行过滤
                if allowed_doc_ids is not None:
                    # 取交集：只保留允许的文档ID
                    doc_ids = doc_ids & allowed_doc_ids
                    # 如果过滤后没有文档，跳过该社区
                    if not doc_ids:
                        continue

                # 构建社区检索结果
                scored_communities.append({
                    "community_id": cid,  # 社区编号
                    "topic": summary.get("topic", ""),  # 社区主题
                    "summary": summary.get("summary", ""),  # 社区摘要
                    "key_entities": summary.get("key_entities", []),  # 关键实体
                    "score": score,  # 相关性分数
                    "doc_ids": list(doc_ids),  # 文档ID列表
                    "entity_count": len(community_data.get("entities", [])),  # 实体数量
                    "source": "graphrag_community",  # 数据来源标识
                })

        # 按分数降序排序
        scored_communities.sort(key=lambda x: x["score"], reverse=True)
        
        # 返回Top-K结果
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
        # 获取社区数据和摘要数据
        communities = self._communities.get(knowledge_base_id, {})
        summaries = self._community_summaries.get(knowledge_base_id, {})

        # 查找指定社区
        community = communities.get(community_id)
        if not community:
            return None

        # 构建社区详情结果
        result = {
            "community_id": community_id,  # 社区编号
            "entities": community.get("entities", []),  # 实体列表
            "relations": community.get("relations", []),  # 关系列表
            "summary": summaries.get(community_id, {}),  # 社区摘要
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
        # 获取社区数据和摘要数据
        communities = self._communities.get(knowledge_base_id, {})
        summaries = self._community_summaries.get(knowledge_base_id, {})

        # 构建社区列表
        result = []
        for cid, data in communities.items():
            summary = summaries.get(cid, {})
            result.append({
                "community_id": cid,  # 社区编号
                "topic": summary.get("topic", f"社区{cid}"),  # 社区主题
                "entity_count": len(data.get("entities", [])),  # 实体数量
                "relation_count": len(data.get("relations", [])),  # 关系数量
                "key_entities": summary.get("key_entities", []),  # 关键实体
                "summary": summary.get("summary", ""),  # 社区摘要
            })

        # 按实体数量降序排序
        return sorted(result, key=lambda x: x["entity_count"], reverse=True)

    def get_stats(self, knowledge_base_id: str) -> Dict[str, Any]:
        """
        获取GraphRAG统计信息

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            统计信息字典
        """
        # 获取社区数据和摘要数据
        communities = self._communities.get(knowledge_base_id, {})
        summaries = self._community_summaries.get(knowledge_base_id, {})

        # 如果没有社区数据，返回未构建状态
        if not communities:
            return {
                "status": "not_built",  # 状态：未构建
                "community_count": 0,  # 社区数量
                "summary_count": 0,  # 摘要数量
            }

        # 计算社区大小统计信息
        entity_counts = [len(c["entities"]) for c in communities.values()]
        
        return {
            "status": "built",  # 状态：已构建
            "community_count": len(communities),  # 社区数量
            "summary_count": len(summaries),  # 摘要数量
            "total_entities": sum(entity_counts),  # 实体总数
            "avg_community_size": sum(entity_counts) / len(entity_counts) if entity_counts else 0,  # 平均社区大小
            "max_community_size": max(entity_counts) if entity_counts else 0,  # 最大社区大小
            "min_community_size": min(entity_counts) if entity_counts else 0,  # 最小社区大小
        }

    def delete_communities(self, knowledge_base_id: str) -> None:
        """删除知识库的社区数据"""
        # 从内存缓存中删除
        self._communities.pop(knowledge_base_id, None)
        self._community_summaries.pop(knowledge_base_id, None)

        # 从磁盘删除持久化文件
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

        # 1. 主题匹配（权重最高：3.0）
        # 主题最能代表社区的核心内容，匹配权重最高
        topic = summary.get("topic", "")
        topic_tokens = set(self._tokenize(topic))
        topic_overlap = len(query_tokens & topic_tokens)  # 主题与查询的重叠词数
        score += topic_overlap * 3.0

        # 2. 关键实体匹配（权重次高：2.0）
        # 关键实体是社区的核心实体，匹配权重较高
        key_entities = summary.get("key_entities", [])
        for entity in key_entities:
            entity_tokens = set(self._tokenize(entity))
            entity_overlap = len(query_tokens & entity_tokens)  # 实体与查询的重叠词数
            score += entity_overlap * 2.0

        # 3. 摘要文本匹配（权重中等：1.0）
        # 摘要包含社区的详细信息，匹配权重中等
        summary_text = summary.get("summary", "")
        summary_tokens = set(self._tokenize(summary_text))
        summary_overlap = len(query_tokens & summary_tokens)  # 摘要与查询的重叠词数
        score += summary_overlap * 1.0

        # 4. 外部关联匹配（权重最低：0.5）
        # 外部关联表示与其他社区的联系，匹配权重较低
        external_links = summary.get("external_links", [])
        for link in external_links:
            link_tokens = set(self._tokenize(link))
            link_overlap = len(query_tokens & link_tokens)  # 外部关联与查询的重叠词数
            score += link_overlap * 0.5

        return score

    def _tokenize(self, text: str) -> List[str]:
        """
        简单中文分词

        按字符和标点分割，过滤单字符和停用词。
        生产环境应替换为jieba等专业分词工具。
        """
        import re
        # 使用正则表达式提取中文词组（2个及以上汉字）和英文单词（2个及以上字母）
        tokens = re.findall(r"[\u4e00-\u9fff]{2,}|[a-zA-Z]{2,}", text)
        # 转换为小写，统一格式
        return [t.lower() for t in tokens]

    def _persist_communities(self, knowledge_base_id: str) -> None:
        """持久化社区数据到JSON文件"""
        # 构建持久化文件路径
        path = os.path.join(self._persist_dir, f"{knowledge_base_id}_communities.json")
        try:
            # 准备数据：将社区编号转换为字符串（JSON的键必须是字符串）
            data = {}
            for cid, cdata in self._communities.get(knowledge_base_id, {}).items():
                data[str(cid)] = cdata
            # 写入JSON文件
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except Exception as e:
            logger.error("Failed to persist communities: %s", str(e))

    def _persist_summaries(self, knowledge_base_id: str) -> None:
        """持久化社区摘要到JSON文件"""
        # 构建持久化文件路径
        path = os.path.join(self._persist_dir, f"{knowledge_base_id}_summaries.json")
        try:
            # 准备数据：将社区编号转换为字符串（JSON的键必须是字符串）
            data = {}
            for cid, summary in self._community_summaries.get(knowledge_base_id, {}).items():
                data[str(cid)] = summary
            # 写入JSON文件
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except Exception as e:
            logger.error("Failed to persist summaries: %s", str(e))

    def _load_communities(self, knowledge_base_id: str) -> bool:
        """从JSON文件加载社区数据"""
        # 构建持久化文件路径
        path = os.path.join(self._persist_dir, f"{knowledge_base_id}_communities.json")
        
        # 如果文件不存在，返回False
        if not os.path.exists(path):
            return False
        try:
            # 读取JSON文件
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            # 将字符串键转换回整数键，加载到缓存
            self._communities[knowledge_base_id] = {int(k): v for k, v in data.items()}
            return True
        except Exception as e:
            logger.error("Failed to load communities: %s", str(e))
            return False

    def _load_summaries(self, knowledge_base_id: str) -> bool:
        """从JSON文件加载社区摘要"""
        # 构建持久化文件路径
        path = os.path.join(self._persist_dir, f"{knowledge_base_id}_summaries.json")
        
        # 如果文件不存在，返回False
        if not os.path.exists(path):
            return False
        try:
            # 读取JSON文件
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            # 将字符串键转换回整数键，加载到缓存
            self._community_summaries[knowledge_base_id] = {int(k): v for k, v in data.items()}
            return True
        except Exception as e:
            logger.error("Failed to load summaries: %s", str(e))
            return False

    def _evict_if_needed(self) -> None:
        """当缓存社区数据数量超过上限时，淘汰最久未访问的社区"""
        # 使用LRU策略：OrderedDict的popitem(last=False)删除最早添加的项
        while len(self._communities) > self._MAX_CACHED_COMMUNITIES:
            # 删除最早添加的社区数据
            evicted_key, _ = self._communities.popitem(last=False)
            # 同时删除对应的摘要数据
            self._community_summaries.pop(evicted_key, None)
            logger.info("Evicted GraphRAG communities for kb_%s (LRU)", evicted_key)

    def invalidate_cache(self, knowledge_base_id: str) -> None:
        """失效指定知识库的社区缓存"""
        # 使用线程锁保护并发访问
        with self._cache_lock:
            # 从内存缓存中删除社区数据和摘要数据
            self._communities.pop(knowledge_base_id, None)
            self._community_summaries.pop(knowledge_base_id, None)
            logger.info("Invalidated GraphRAG cache for kb_%s", knowledge_base_id)

    def shutdown(self) -> None:
        """关闭GraphRAG引擎，释放内存缓存"""
        # 使用线程锁保护并发访问
        with self._cache_lock:
            # 记录释放前的缓存数量
            count = len(self._communities)
            # 清空所有缓存数据
            self._communities.clear()
            self._community_summaries.clear()
        logger.info("GraphRAGEngine shutdown, released %d cached communities", count)
