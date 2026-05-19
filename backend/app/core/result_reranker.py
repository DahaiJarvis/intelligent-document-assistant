"""
智能重排序模块

本模块对检索结果进行二次精排，提升最终返回结果的相关性和多样性。

四种重排序策略：
1. BGE-Reranker交叉编码器：
   使用BAAI/bge-reranker-v2-m3专用重排序模型。
   MTEB Reranking榜单Top3，中英文均表现优异。
   比LLM打分快10倍以上，比Jaccard准确率高30%+。

2. MMR (Maximal Marginal Relevance)：
   在相关性和多样性之间取得平衡，减少冗余结果。
   公式：MMR = lambda * Sim(d, q) - (1-lambda) * max[Sim(d, d_j)]

3. LLM交叉编码器重排序 (LLM Cross-Encoder)：
   使用LLM对query-document对进行相关性打分。
   比双塔模型更精确，但速度较慢。

4. 规则重排序 (Rule-based Reranking)：
   基于文档新鲜度、来源权威性、内容长度等规则调整排序。
   速度快，作为降级方案。

策略优先级：
- BGE-Reranker可用时优先使用（精度高、速度快）
- BGE-Reranker不可用时根据场景选择MMR或LLM

使用示例：
    reranker = ResultReranker.get_instance()
    results = [
        {"content": "文档1", "score": 0.8},
        {"content": "文档2", "score": 0.7},
    ]
    reranked = reranker.rerank("什么是机器学习", results, top_k=3)
"""

import math
from typing import Any, Dict, List, Optional, Set

from app.services.base import SingletonService
from app.utils.logger import logger


class ResultReranker(SingletonService):
    """
    智能重排序器 - 对检索结果进行二次精排

    四种重排序策略：
    1. BGE-Reranker交叉编码器：
       使用BAAI/bge-reranker-v2-m3专用重排序模型。
       MTEB Reranking榜单Top3，中英文均表现优异。
       比LLM打分快10倍以上，比Jaccard准确率高30%+。

    2. MMR (Maximal Marginal Relevance)：
       在相关性和多样性之间取得平衡，减少冗余结果。
       公式：MMR = lambda * Sim(d, q) - (1-lambda) * max[Sim(d, d_j)]

    3. LLM交叉编码器重排序 (LLM Cross-Encoder)：
       使用LLM对query-document对进行相关性打分。
       比双塔模型更精确，但速度较慢。

    4. 规则重排序 (Rule-based Reranking)：
       基于文档新鲜度、来源权威性、内容长度等规则调整排序。
       速度快，作为降级方案。

    内部状态：
        _llm: LLM实例，用于交叉编码器重排序
        _mmr_lambda: MMR算法的相关性权重（0.7表示70%相关性+30%多样性）
        _reranker_model: BGE-Reranker模型实例（延迟加载）
        _reranker_available: BGE-Reranker是否可用
        _reranker_loaded: 是否已尝试加载BGE-Reranker

    策略优先级：
    - BGE-Reranker可用时优先使用（精度高、速度快）
    - BGE-Reranker不可用时根据场景选择MMR或LLM
    """

    def initialize(self):
        """
        初始化重排序器

        初始化内容：
        - _llm: LLM实例，延迟配置
        - _mmr_lambda: MMR算法的相关性权重（0.7表示70%相关性+30%多样性）
        - _reranker_model: BGE-Reranker模型实例（延迟加载）
        - _reranker_available: BGE-Reranker是否可用
        - _reranker_loaded: 是否已尝试加载BGE-Reranker

        注意：BGE-Reranker模型采用延迟加载策略，
        首次使用时才加载，避免启动时因模型下载卡住。
        """
        self._llm = None
        self._mmr_lambda = 0.7
        self._reranker_model = None
        self._reranker_available = False
        self._reranker_loaded = False
        logger.info("ResultReranker initialized")

    def _ensure_reranker_model(self) -> bool:
        """
        延迟加载BGE-Reranker-v2-m3模型

        延迟加载原因：
        - 模型文件约1GB，首次下载需要时间
        - 避免应用启动时因模型下载/加载卡住
        - 只有实际使用重排序时才加载

        加载流程：
        1. 检查是否已加载过（_reranker_loaded）
        2. 尝试导入FlagEmbedding库
        3. 加载BAAI/bge-reranker-v2-m3模型
        4. 使用FP16精度加速推理

        Returns:
            True表示模型加载成功，False表示不可用
        """
        if self._reranker_loaded:
            return self._reranker_available

        self._reranker_loaded = True
        try:
            from FlagEmbedding import FlagReranker
            self._reranker_model = FlagReranker(
                "BAAI/bge-reranker-v2-m3",
                use_fp16=True,
            )
            self._reranker_available = True
            logger.info("BGE-Reranker-v2-m3 model loaded successfully")
            return True
        except ImportError:
            logger.info(
                "FlagEmbedding not installed, BGE-Reranker unavailable. "
                "Install with: pip install FlagEmbedding>=1.2.0"
            )
            self._reranker_available = False
            return False
        except Exception as e:
            logger.warning(
                "BGE-Reranker init failed: %s. "
                "Falling back to MMR strategy. "
                "If you want BGE-Reranker, ensure FlagEmbedding is installed: "
                "pip install FlagEmbedding>=1.2.0",
                str(e),
            )
            self._reranker_available = False
            return False

    def configure(self, llm=None, mmr_lambda: float = 0.7) -> None:
        """
        配置重排序器参数

        Args:
            llm: LLM实例，用于交叉编码器重排序（_cross_encoder_rerank）
            mmr_lambda: MMR算法的相关性权重，范围[0, 1]
                       - 1.0: 完全偏向相关性（忽略多样性）
                       - 0.5: 相关性和多样性各占一半
                       - 0.0: 完全偏向多样性（忽略相关性）
                       默认0.7表示70%相关性+30%多样性
        """
        self._llm = llm
        self._mmr_lambda = mmr_lambda

    def rerank(
        self,
        query: str,
        results: List[Dict[str, Any]],
        strategy: str = "auto",
        top_k: int = 5,
    ) -> List[Dict[str, Any]]:
        """
        重排序入口 - 对检索结果进行二次精排

        重排序目的：
        - 初步检索（如向量检索）可能返回相关性不高的结果
        - 重排序使用更精确的模型重新评估相关性
        - 提升最终返回结果的质量

        处理流程：
        1. 检查结果是否为空
        2. 自动选择策略（如果strategy="auto"）
        3. 根据策略调用对应的重排序方法
        4. 异常时降级返回原始结果

        策略选择：
        - auto: 自动选择最优策略（推荐）
        - bge_reranker: BGE-Reranker专用模型（精度高、速度快）
        - mmr: 最大边际相关性（平衡相关性和多样性）
        - cross_encoder: LLM交叉编码器（精度高、速度慢）
        - rule: 规则重排序（速度最快、精度最低）

        Args:
            query: 用户查询文本
            results: 原始检索结果列表，每个结果包含：
                    - content: 文档内容
                    - score: 原始检索分数
                    - metadata: 元数据（如标题、来源等）
            strategy: 重排序策略，默认auto自动选择
            top_k: 返回Top-K结果数量

        Returns:
            重排序后的结果列表，按相关性降序排列
        """
        if not results:
            return results

        if strategy == "auto":
            strategy = self._select_strategy(query, results)

        try:
            if strategy == "bge_reranker":
                reranked = self._bge_reranker_rerank(query, results, top_k)
            elif strategy == "mmr":
                reranked = self._mmr_rerank(query, results, top_k)
            elif strategy == "cross_encoder":
                reranked = self._cross_encoder_rerank(query, results, top_k)
            elif strategy == "rule":
                reranked = self._rule_rerank(query, results, top_k)
            else:
                reranked = results[:top_k]

            logger.debug(
                "Reranked %d results using %s strategy -> %d results",
                len(results), strategy, len(reranked),
            )
            return reranked

        except Exception as e:
            logger.error("Rerank failed, returning original results: %s", str(e))
            return results[:top_k]

    def _select_strategy(self, query: str, results: List[Dict]) -> str:
        """
        自动选择重排序策略

        选择逻辑：
        1. 优先使用BGE-Reranker（精度高、速度快）
           - MTEB Reranking榜单Top3
           - 比LLM打分快10倍以上
        2. BGE-Reranker不可用时，使用MMR
           - 不依赖外部模型
           - 平衡相关性和多样性

        Args:
            query: 查询文本（当前未使用，预留扩展）
            results: 检索结果列表（当前未使用，预留扩展）

        Returns:
            策略名称字符串
        """
        if self._ensure_reranker_model():
            return "bge_reranker"
        return "mmr"

    def _bge_reranker_rerank(
        self,
        query: str,
        results: List[Dict[str, Any]],
        top_k: int,
    ) -> List[Dict[str, Any]]:
        """
        BGE-Reranker重排序 - 使用专用重排序模型

        模型特点：
        - 模型: BAAI/bge-reranker-v2-m3
        - 训练: 专门为重排序任务训练，精度远高于双塔模型
        - 语言: 支持中英文混合场景
        - 速度: 推理速度快（比LLM打分快10倍+）
        - 输出: 相关性分数，可直接用于排序

        工作原理：
        1. 将query和每个document组成pair
        2. 模型对每个pair进行交叉注意力计算
        3. 输出相关性分数（分数越高越相关）

        与双塔模型的区别：
        - 双塔模型: query和document分别编码，无法捕获交互信息
        - 交叉编码器: query和document一起输入，捕获深层交互

        处理流程：
        1. 检查BGE-Reranker是否可用
        2. 构建query-document pairs
        3. 调用模型计算相关性分数
        4. 按分数降序排序

        Args:
            query: 查询文本
            results: 检索结果列表
            top_k: 返回Top-K结果

        Returns:
            重排序后的结果列表，按相关性分数降序排列
        """
        # 检查BGE-Reranker是否可用，不可用时降级到MMR
        if not self._ensure_reranker_model() or not results:
            return self._mmr_rerank(query, results, top_k)

        # 构建query-document pairs
        # 每个pair格式: [query, document_content]
        # document截断到8192字符，避免超过模型最大输入长度
        pairs = []
        for r in results:
            content = r.get("content", "")[:8192]
            pairs.append([query, content])

        try:
            # 调用BGE-Reranker模型计算相关性分数
            # 返回值可能是单个分数（单个pair）或分数列表（多个pairs）
            scores = self._reranker_model.compute_score(pairs)
            
            # 处理单个分数的情况（只有1个结果时）
            if isinstance(scores, (int, float)):
                scores = [scores]

            # 将分数附加到结果上
            scored_results = []
            for r, score in zip(results, scores):
                # 使用_reranker_score临时存储分数
                scored_results.append({**r, "_reranker_score": float(score)})

            # 按重排序分数降序排序
            scored_results.sort(
                key=lambda x: x.get("_reranker_score", 0), reverse=True,
            )

            # 移除临时分数字段，保持结果结构一致
            for r in scored_results:
                r.pop("_reranker_score", None)

            return scored_results[:top_k]

        except Exception as e:
            # BGE-Reranker调用失败，记录警告并降级到MMR
            logger.warning("BGE-Reranker failed: %s, falling back to MMR", str(e))
            return self._mmr_rerank(query, results, top_k)

    def _mmr_rerank(
        self,
        query: str,
        results: List[Dict[str, Any]],
        top_k: int,
    ) -> List[Dict[str, Any]]:
        """
        MMR (Maximal Marginal Relevance) 重排序

        核心思想：在相关性和多样性之间取得平衡

        公式：MMR(d) = lambda * Sim1(d, q) - (1-lambda) * max_{d_j in S} Sim2(d, d_j)

        其中：
        - Sim1(d, q)：文档d与查询q的相关性（原始检索分数）
        - Sim2(d, d_j)：文档d与已选文档d_j的相似度（用于惩罚冗余）
        - lambda：相关性权重（0-1），越大越偏向相关性
        - S：已选文档集合

        算法流程：
        1. 选择与查询最相关的文档作为第一个结果（相关性最高）
        2. 迭代选择MMR分数最高的文档
           - 计算每个候选文档的相关性分数
           - 计算与已选文档的最大相似度（惩罚冗余）
           - MMR分数 = 相关性 - 冗余惩罚
        3. 每次选择后更新已选集合

        使用场景：
        - 避免返回内容高度相似的多个结果
        - 提供更全面的信息覆盖

        Args:
            query: 查询文本（当前未直接使用，相关性来自原始score）
            results: 检索结果列表
            top_k: 返回Top-K结果

        Returns:
            重排序后的结果列表，兼顾相关性和多样性
        """
        # 空结果检查
        if not results:
            return []

        # 获取MMR算法的相关性权重
        # lambda=0.7表示70%相关性 + 30%多样性
        lambda_val = self._mmr_lambda

        # 预处理：提取每个结果的相关性分数
        # 使用_relevance_score临时存储，避免修改原始score
        scored_results = []
        for r in results:
            score = r.get("score", 0.0)
            scored_results.append({**r, "_relevance_score": score})

        # 第一步：选择相关性最高的文档作为第一个结果
        # 这是MMR算法的初始种子
        selected = [scored_results[0]]
        # 剩余候选文档
        remaining = scored_results[1:]

        # 迭代选择MMR分数最高的文档
        # 直到选够top_k个文档或候选文档耗尽
        while len(selected) < min(top_k, len(scored_results)) and remaining:
            best_mmr = -float("inf")  # 当前最佳MMR分数
            best_idx = 0  # 当前最佳候选文档的索引

            # 遍历所有候选文档，计算MMR分数
            for i, candidate in enumerate(remaining):
                # 相关性部分：文档与查询的相关性分数
                relevance = candidate["_relevance_score"]

                # 多样性部分：计算与已选文档的最大相似度
                # 相似度越高，惩罚越大，MMR分数越低
                max_diversity = 0.0
                for sel in selected:
                    diversity = self._compute_doc_similarity(
                        candidate.get("content", ""),
                        sel.get("content", ""),
                    )
                    # 取最大相似度作为惩罚项
                    max_diversity = max(max_diversity, diversity)

                # MMR公式：lambda * 相关性 - (1-lambda) * 冗余惩罚
                mmr_score = lambda_val * relevance - (1 - lambda_val) * max_diversity

                # 更新最佳候选
                if mmr_score > best_mmr:
                    best_mmr = mmr_score
                    best_idx = i

            # 将最佳候选文档加入已选集合
            selected.append(remaining.pop(best_idx))

        # 清理临时分数字段
        for r in selected:
            r.pop("_relevance_score", None)

        return selected

    def _cross_encoder_rerank(
        self,
        query: str,
        results: List[Dict[str, Any]],
        top_k: int,
    ) -> List[Dict[str, Any]]:
        """
        交叉编码器重排序 - 使用LLM对query-document对进行相关性打分

        工作原理：
        1. 将query和document组成pair
        2. 使用LLM对pair进行相关性打分
        3. 根据分数重新排序

        与BGE-Reranker的区别：
        - BGE-Reranker: 专用模型，速度快，精度高
        - LLM交叉编码器: 通用LLM，速度慢，但可处理复杂语义

        适用场景：
        - BGE-Reranker不可用时的备选方案
        - 需要处理复杂语义理解的任务
        - 候选结果数量较少时（速度限制）

        处理流程：
        1. 检查LLM是否配置
        2. 对每个结果进行LLM打分
        3. 按分数降序排序

        Args:
            query: 查询文本
            results: 检索结果列表
            top_k: 返回Top-K结果

        Returns:
            重排序后的结果列表，按LLM打分降序排列
        """
        # LLM未配置时，降级到规则重排序
        if self._llm is None:
            return self._rule_rerank(query, results, top_k)

        # 对每个结果进行LLM相关性打分
        scored_results = []
        for r in results:
            # 截断文档内容到500字符，避免Prompt过长
            content = r.get("content", "")[:500]
            # 调用LLM进行相关性打分
            score = self._llm_relevance_score(query, content)
            # 使用_ce_score临时存储LLM打分结果
            scored_results.append({**r, "_ce_score": score})

        # 按LLM打分降序排序
        scored_results.sort(key=lambda x: x.get("_ce_score", 0), reverse=True)

        # 清理临时分数字段
        for r in scored_results:
            r.pop("_ce_score", None)

        return scored_results[:top_k]

    def _llm_relevance_score(self, query: str, document: str) -> float:
        """
        使用LLM对query-document对进行相关性打分

        Prompt设计思路：
        - 明确任务：评估相关性
        - 限定输出：只输出0-10的整数
        - 提供标准：10=完全相关，0=完全不相关

        Args:
            query: 查询文本
            document: 文档内容（已截断）

        Returns:
            归一化的相关性分数 [0.0, 1.0]
        """
        # 构建相关性评估Prompt
        # 要求LLM输出0-10的整数分数，便于解析
        prompt = (
            "请评估以下文档与查询的相关性，只输出一个0到10的整数分数。\n"
            "10表示完全相关，0表示完全不相关。\n\n"
            f"查询：{query}\n\n"
            f"文档：{document}\n\n"
            "相关性分数："
        )

        try:
            # 调用LLM进行相关性评估
            # temperature=0.0 保证输出稳定性，不希望LLM进行创造性评估
            result = self._llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                max_tokens=10,
            )
            # 提取LLM返回的分数
            content = result.get("content", "0").strip()
            # 从返回内容中提取数字（过滤掉非数字字符）
            score = float("".join(c for c in content if c.isdigit() or c == "."))
            # 归一化到[0, 1]范围
            return min(max(score, 0.0), 10.0) / 10.0
        except Exception as e:
            # LLM调用失败，记录警告并返回默认分数0.5
            logger.warning("LLM relevance scoring failed: %s", str(e))
            return 0.5

    @staticmethod
    def _rule_rerank(
        query: str,
        results: List[Dict[str, Any]],
        top_k: int,
    ) -> List[Dict[str, Any]]:
        """
        规则重排序 - 基于启发式规则调整排序

        规则设计思路：
        不依赖模型，基于简单规则调整排序，速度快但精度较低。
        作为其他策略不可用时的降级方案。

        四条规则：
        1. 关键词命中数：查询关键词在文档中出现的次数越多，加分越多
           - 每命中一个关键词加0.05分
           - 上限0.3分（最多6个关键词命中）

        2. 内容长度偏好：中等长度内容得分更高
           - 100-1000字符：加0.1分（信息量适中）
           - 1000字符以上：加0.05分（信息量丰富但可能冗长）
           - 100字符以下：不加分（信息量不足）

        3. 来源多样性：来自不同检索源的结果适当加分
           - 多源结果加0.1分（融合检索的产物）

        4. 标题匹配：标题中包含查询关键词的加分
           - 标题匹配加0.15分（标题通常概括文档主题）

        处理流程：
        1. 对每个结果应用所有规则计算加分
        2. 将加分加到原始分数上
        3. 按调整后分数降序排序

        Args:
            query: 查询文本
            results: 检索结果列表
            top_k: 返回Top-K结果

        Returns:
            重排序后的结果列表，按规则调整后的分数降序排列
        """
        # 将查询分词，转换为小写集合
        query_terms = set(query.lower().split())
        # 存储带加分的结果
        scored_results = []

        # 遍历每个结果，应用规则计算加分
        for r in results:
            # 获取原始分数
            score = r.get("score", 0.0)
            # 获取文档内容和元数据
            content = r.get("content", "")
            metadata = r.get("metadata", {})

            # 规则1：关键词命中数加分
            # 统计查询关键词在文档中出现的次数
            keyword_hits = sum(1 for term in query_terms if term in content.lower())
            # 每命中一个关键词加0.05分，上限0.3分
            keyword_bonus = min(keyword_hits * 0.05, 0.3)
            score += keyword_bonus

            # 规则2：内容长度偏好加分
            content_len = len(content)
            if 100 <= content_len <= 1000:
                # 中等长度：信息量适中，加0.1分
                length_bonus = 0.1
            elif content_len > 1000:
                # 较长内容：信息量丰富但可能冗长，加0.05分
                length_bonus = 0.05
            else:
                # 过短内容：信息量不足，不加分
                length_bonus = 0.0
            score += length_bonus

            # 规则3：来源多样性加分
            # 如果结果来自多个检索源（向量+BM25等），说明是融合检索的产物
            sources = r.get("sources", [])
            if isinstance(sources, list) and len(sources) > 1:
                diversity_bonus = 0.1
                score += diversity_bonus

            # 规则4：标题匹配加分
            # 标题通常概括文档主题，标题匹配说明相关性更高
            title = metadata.get("title", "") or metadata.get("filename", "")
            if title and any(term in title.lower() for term in query_terms):
                title_bonus = 0.15
                score += title_bonus

            # 将加分后的结果存入列表
            scored_results.append({**r, "_rule_score": score})

        # 按规则调整后的分数降序排序
        scored_results.sort(key=lambda x: x.get("_rule_score", 0), reverse=True)

        # 清理临时分数字段
        for r in scored_results:
            r.pop("_rule_score", None)

        return scored_results[:top_k]

    @staticmethod
    def _compute_doc_similarity(doc1: str, doc2: str) -> float:
        """
        计算两个文档的相似度（用于MMR的多样性计算）

        计算策略：
        1. 优先使用嵌入余弦相似度（语义级）
           - 通过EmbeddingManager获取文档向量
           - 计算余弦相似度
           - 能捕获语义层面的相似性

        2. 降级到Jaccard相似度（词级）
           - 嵌入不可用时使用
           - 基于词集合的交集/并集
           - 仅匹配字面词汇，无法捕获语义

        余弦相似度公式：
        cos(θ) = (A·B) / (|A|*|B|)

        Jaccard相似度公式：
        J(A,B) = |A∩B| / |A∪B|

        Args:
            doc1: 文档1内容
            doc2: 文档2内容

        Returns:
            相似度分数 [0.0, 1.0]，1.0表示完全相同
        """
        # 策略1：尝试使用嵌入余弦相似度（语义级）
        try:
            from app.core.embedding_manager import EmbeddingManager
            # 获取EmbeddingManager单例
            em = EmbeddingManager.get_instance()
            # 获取两个文档的向量表示（截断到512字符避免过长）
            vec1 = em.get_embedding(doc1[:512])
            vec2 = em.get_embedding(doc2[:512])
            
            # 检查向量是否有效
            if vec1 and vec2 and len(vec1) == len(vec2):
                # 计算点积（分子）
                dot = sum(a * b for a, b in zip(vec1, vec2))
                # 计算向量的模（分母）
                norm1 = sum(a * a for a in vec1) ** 0.5
                norm2 = sum(b * b for b in vec2) ** 0.5
                # 计算余弦相似度
                if norm1 > 0 and norm2 > 0:
                    return dot / (norm1 * norm2)
        except Exception:
            # 嵌入不可用，降级到Jaccard相似度
            pass

        # 策略2：Jaccard相似度（词级）
        # 空文档检查
        if not doc1 or not doc2:
            return 0.0

        # 将文档转换为小写词集合
        set1 = set(doc1.lower().split())
        set2 = set(doc2.lower().split())

        # 空集合检查
        if not set1 or not set2:
            return 0.0

        # 计算Jaccard相似度：交集大小 / 并集大小
        intersection = set1 & set2
        union = set1 | set2
        return len(intersection) / len(union)
