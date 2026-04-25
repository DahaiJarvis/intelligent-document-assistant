import math
from typing import Any, Dict, List, Optional, Set

from app.services.base import SingletonService
from app.utils.logger import logger


class ResultReranker(SingletonService):
    """
    智能重排序器 - 对检索结果进行二次精排

    三种重排序策略：
    1. MMR (Maximal Marginal Relevance)：
       在相关性和多样性之间取得平衡，减少冗余结果。
       公式：MMR = λ * Sim(d, q) - (1-λ) * max[Sim(d, d_j)]

    2. 交叉编码器重排序 (Cross-Encoder Reranking)：
       使用LLM对query-document对进行相关性打分。
       比双塔模型更精确，但速度较慢。

    3. 规则重排序 (Rule-based Reranking)：
       基于文档新鲜度、来源权威性、内容长度等规则调整排序。
       速度快，作为降级方案。

    使用场景：
    - 检索结果冗余度高 → MMR
    - 需要精确排序 → Cross-Encoder
    - LLM不可用 → Rule-based
    """

    def initialize(self):
        self._llm = None
        self._mmr_lambda = 0.7
        logger.info("ResultReranker initialized")

    def configure(self, llm=None, mmr_lambda: float = 0.7) -> None:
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
        重排序入口

        Args:
            query: 查询文本
            results: 原始检索结果列表
            strategy: 重排序策略（auto/mmr/cross_encoder/rule）
            top_k: 返回Top-K结果

        Returns:
            重排序后的结果列表
        """
        if not results:
            return results

        if strategy == "auto":
            strategy = self._select_strategy(query, results)

        try:
            if strategy == "mmr":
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

    @staticmethod
    def _select_strategy(query: str, results: List[Dict]) -> str:
        """
        自动选择重排序策略

        规则：
        1. 结果数量多且可能冗余 → MMR
        2. 结果数量少且需要精确 → Cross-Encoder
        3. 默认 → MMR
        """
        if len(results) > 8:
            return "mmr"
        return "mmr"

    def _mmr_rerank(
        self,
        query: str,
        results: List[Dict[str, Any]],
        top_k: int,
    ) -> List[Dict[str, Any]]:
        """
        MMR (Maximal Marginal Relevance) 重排序

        核心思想：在相关性和多样性之间取得平衡

        公式：MMR(d) = λ * Sim1(d, q) - (1-λ) * max_{d_j ∈ S} Sim2(d, d_j)

        其中：
        - Sim1(d, q)：文档d与查询q的相关性
        - Sim2(d, d_j)：文档d与已选文档d_j的相似度
        - λ：相关性权重（0-1），越大越偏向相关性
        - S：已选文档集合

        算法流程：
        1. 选择与查询最相关的文档作为第一个结果
        2. 迭代选择MMR分数最高的文档
        3. 每次选择后更新已选集合
        """
        if not results:
            return []

        lambda_val = self._mmr_lambda
        scored_results = []
        for r in results:
            score = r.get("score", 0.0)
            scored_results.append({**r, "_relevance_score": score})

        selected = [scored_results[0]]
        remaining = scored_results[1:]

        while len(selected) < min(top_k, len(scored_results)) and remaining:
            best_mmr = -float("inf")
            best_idx = 0

            for i, candidate in enumerate(remaining):
                relevance = candidate["_relevance_score"]

                max_diversity = 0.0
                for sel in selected:
                    diversity = self._compute_doc_similarity(
                        candidate.get("content", ""),
                        sel.get("content", ""),
                    )
                    max_diversity = max(max_diversity, diversity)

                mmr_score = lambda_val * relevance - (1 - lambda_val) * max_diversity

                if mmr_score > best_mmr:
                    best_mmr = mmr_score
                    best_idx = i

            selected.append(remaining.pop(best_idx))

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

        比双塔模型更精确，因为可以在注意力机制中捕获query和document的交互。
        但速度较慢，适合对少量候选结果进行精排。
        """
        if self._llm is None:
            return self._rule_rerank(query, results, top_k)

        scored_results = []
        for r in results:
            content = r.get("content", "")[:500]
            score = self._llm_relevance_score(query, content)
            scored_results.append({**r, "_ce_score": score})

        scored_results.sort(key=lambda x: x.get("_ce_score", 0), reverse=True)

        for r in scored_results:
            r.pop("_ce_score", None)

        return scored_results[:top_k]

    def _llm_relevance_score(self, query: str, document: str) -> float:
        """
        使用LLM对query-document对进行相关性打分

        Prompt设计：让LLM输出0-10的相关性分数
        """
        prompt = (
            "请评估以下文档与查询的相关性，只输出一个0到10的整数分数。\n"
            "10表示完全相关，0表示完全不相关。\n\n"
            f"查询：{query}\n\n"
            f"文档：{document}\n\n"
            "相关性分数："
        )

        try:
            result = self._llm.chat(
                messages=[{"role": "user", "content": prompt}],
                temperature=0.0,
                max_tokens=10,
            )
            content = result.get("content", "0").strip()
            score = float("".join(c for c in content if c.isdigit() or c == "."))
            return min(max(score, 0.0), 10.0) / 10.0
        except Exception as e:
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

        规则：
        1. 关键词命中数：查询关键词在文档中出现的次数
        2. 内容长度偏好：中等长度内容得分更高
        3. 来源多样性：来自不同检索源的结果适当加分
        4. 标题匹配：标题中包含查询关键词的加分
        """
        query_terms = set(query.lower().split())
        scored_results = []

        for r in results:
            score = r.get("score", 0.0)
            content = r.get("content", "")
            metadata = r.get("metadata", {})

            keyword_hits = sum(1 for term in query_terms if term in content.lower())
            keyword_bonus = min(keyword_hits * 0.05, 0.3)
            score += keyword_bonus

            content_len = len(content)
            if 100 <= content_len <= 1000:
                length_bonus = 0.1
            elif content_len > 1000:
                length_bonus = 0.05
            else:
                length_bonus = 0.0
            score += length_bonus

            sources = r.get("sources", [])
            if isinstance(sources, list) and len(sources) > 1:
                diversity_bonus = 0.1
                score += diversity_bonus

            title = metadata.get("title", "") or metadata.get("filename", "")
            if title and any(term in title.lower() for term in query_terms):
                title_bonus = 0.15
                score += title_bonus

            scored_results.append({**r, "_rule_score": score})

        scored_results.sort(key=lambda x: x.get("_rule_score", 0), reverse=True)

        for r in scored_results:
            r.pop("_rule_score", None)

        return scored_results[:top_k]

    @staticmethod
    def _compute_doc_similarity(doc1: str, doc2: str) -> float:
        """
        计算两个文档的相似度（用于MMR的多样性计算）

        使用Jaccard相似度：速度快，无需额外模型
        """
        if not doc1 or not doc2:
            return 0.0

        set1 = set(doc1.lower().split())
        set2 = set(doc2.lower().split())

        if not set1 or not set2:
            return 0.0

        intersection = set1 & set2
        union = set1 | set2
        return len(intersection) / len(union)
