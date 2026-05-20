"""
检索评估器 - 无标注数据场景下的检索质量评估

评估指标：
1. 冗余率(Redundancy Rate): 检索结果中语义高度相似文档对的占比，纯向量计算，无需LLM
2. Precision@K: 前K个检索结果中相关文档的比例
3. Recall@K: 前K个检索结果对关键信息点的覆盖比例
4. MRR(Mean Reciprocal Rank): 第一个相关文档排名的倒数
5. NDCG(Normalized Discounted Cumulative Gain): 排序质量评估

评估模式：
- embedding模式（默认）：零LLM调用，基于检索score和关键词覆盖计算
  - Precision@K/MRR/NDCG: 直接使用检索score判定相关性和分档
  - Recall@K: 基于查询关键词在文档中的覆盖率
- llm模式：2次LLM调用，更精准但消耗Token
  - 调用1(batch_judge_and_score)：批量相关性判断+分档评分
  - 调用2(batch_recall_evaluate)：关键信息点提取+覆盖检查

设计原则：
- 评估与主流程解耦，不修改检索逻辑
- 默认使用embedding模式，零Token开销
- LLM模式作为高精度选项，按需启用
"""

import json
import math
import re
from itertools import combinations
from typing import Any, Dict, List

from app.utils.logger import logger
from app.utils.helpers import get_prompt_manager


def _get_embedding_manager():
    """获取EmbeddingManager单例"""
    try:
        from app.core.embedding_manager import EmbeddingManager
        return EmbeddingManager.get_instance()
    except Exception as e:
        logger.warning("Failed to get EmbeddingManager: %s", str(e))
        return None


class RetrievalEvaluator:
    """
    检索评估器 - 无标注数据场景下的检索质量评估

    支持两种评估模式：
    - embedding模式（默认）：零LLM调用，基于检索score和关键词覆盖
    - llm模式：2次LLM调用，更精准但消耗Token

    使用方式：
        # embedding模式（默认，零Token开销）
        evaluator = RetrievalEvaluator()
        metrics = evaluator.evaluate(
            query="什么是机器学习",
            results=[{"content": "...", "score": 0.8}, ...],
            top_k=5,
        )

        # llm模式（高精度，消耗Token）
        evaluator = RetrievalEvaluator(llm=llm_client)
        metrics = evaluator.evaluate(
            query="什么是机器学习",
            results=[{"content": "...", "score": 0.8}, ...],
            top_k=5,
            evaluation_mode="llm",
        )
    """

    REDUNDANCY_SIMILARITY_THRESHOLD = 0.85
    RELEVANCE_SCORE_THRESHOLD = 0.5
    SCORE_GRADE_HIGH = 0.7
    SCORE_GRADE_PARTIAL = 0.4

    def __init__(self, llm=None):
        self._llm = llm

    def evaluate(
        self,
        query: str,
        results: List[Dict[str, Any]],
        top_k: int = 5,
        evaluation_mode: str = "embedding",
    ) -> Dict[str, Any]:
        """
        执行完整检索评估，返回所有指标

        Args:
            query: 用户查询
            results: 检索结果列表，每个结果需包含content字段
            top_k: 评估前K个结果
            evaluation_mode: 评估模式
                - "embedding"（默认）: 零LLM调用，基于检索score和关键词覆盖
                - "llm": 2次LLM调用，更精准但消耗Token

        Returns:
            包含所有检索评估指标的字典
        """
        top_results = results[:top_k]

        redundancy_rate = self.compute_redundancy_rate(top_results)

        if evaluation_mode == "llm":
            relevance_judgments, relevance_scores = self._batch_judge_and_score(query, top_results)
            precision_at_k = self.compute_precision_at_k(relevance_judgments)
            mrr = self.compute_mrr(relevance_judgments)
            ndcg = self.compute_ndcg(relevance_scores)
            recall_at_k = self._batch_recall_evaluate(query, top_results)
        else:
            relevance_judgments, relevance_scores = self._score_based_judge_and_score(top_results)
            precision_at_k = self.compute_precision_at_k(relevance_judgments)
            mrr = self.compute_mrr(relevance_judgments)
            ndcg = self.compute_ndcg(relevance_scores)
            recall_at_k = self._compute_token_coverage_recall(query, top_results)

        return {
            "redundancy_rate": redundancy_rate,
            f"precision@{top_k}": precision_at_k,
            f"recall@{top_k}": recall_at_k,
            "mrr": mrr,
            "ndcg": ndcg,
            "relevance_judgments": relevance_judgments,
            "relevance_scores": relevance_scores,
            "evaluation_mode": evaluation_mode,
            "evaluated_count": len(top_results),
        }

    def compute_redundancy_rate(
        self,
        results: List[Dict[str, Any]],
        threshold: float = 0.0,
    ) -> float:
        """
        计算冗余率 - 检索结果中语义高度相似文档对的占比

        原理：对检索结果两两计算余弦相似度，超过阈值的视为冗余
        公式：冗余率 = 相似度超过阈值的文档对数 / 总文档对数

        纯向量计算，无需LLM调用

        Args:
            results: 检索结果列表
            threshold: 冗余判定阈值，默认使用0.85

        Returns:
            冗余率，0.0-1.0之间
        """
        if threshold <= 0:
            threshold = self.REDUNDANCY_SIMILARITY_THRESHOLD

        if len(results) < 2:
            return 0.0

        embedding_mgr = _get_embedding_manager()
        if embedding_mgr is None:
            logger.warning("EmbeddingManager不可用，无法计算冗余率")
            return 0.0

        contents = []
        for r in results:
            content = r.get("content", "")
            if not content:
                content = r.get("text", "")
            contents.append(content)

        valid_pairs = []
        skip_indices = set()
        for i, c in enumerate(contents):
            if not c or len(c.strip()) < 5:
                skip_indices.add(i)

        for i, j in combinations(range(len(contents)), 2):
            if i in skip_indices or j in skip_indices:
                continue
            valid_pairs.append((i, j))

        if not valid_pairs:
            return 0.0

        embeddings = []
        for i, c in enumerate(contents):
            if i in skip_indices:
                embeddings.append(None)
            else:
                try:
                    emb = embedding_mgr.get_embedding(c[:500])
                    embeddings.append(emb)
                except Exception as e:
                    logger.warning("获取向量失败(index=%d): %s", i, str(e))
                    embeddings.append(None)

        redundant_count = 0
        for i, j in valid_pairs:
            emb_i = embeddings[i]
            emb_j = embeddings[j]
            if emb_i is None or emb_j is None:
                continue
            sim = self._cosine_similarity(emb_i, emb_j)
            if sim >= threshold:
                redundant_count += 1

        return round(redundant_count / len(valid_pairs), 4)

    def compute_precision_at_k(
        self,
        relevance_judgments: List[bool],
    ) -> float:
        """
        计算Precision@K - 前K个结果中相关文档的比例

        公式：Precision@K = 相关文档数 / K

        Args:
            relevance_judgments: 对每个文档的相关性判断结果列表

        Returns:
            Precision@K值，0.0-1.0之间
        """
        if not relevance_judgments:
            return 0.0
        relevant_count = sum(1 for j in relevance_judgments if j)
        return round(relevant_count / len(relevance_judgments), 4)

    def compute_mrr(
        self,
        relevance_judgments: List[bool],
    ) -> float:
        """
        计算MRR(Mean Reciprocal Rank) - 第一个相关文档排名的倒数

        公式：MRR = 1 / 第一个相关文档的排名位置
        如果没有相关文档，MRR = 0

        Args:
            relevance_judgments: 对每个文档的相关性判断结果列表

        Returns:
            MRR值，0.0-1.0之间
        """
        for i, is_relevant in enumerate(relevance_judgments):
            if is_relevant:
                return round(1.0 / (i + 1), 4)
        return 0.0

    def compute_ndcg(
        self,
        relevance_scores: List[int],
    ) -> float:
        """
        计算NDCG(Normalized Discounted Cumulative Gain) - 排序质量评估

        原理：
        1. DCG = sum(relevance_i / log2(i+1))，i从1开始
        2. Ideal DCG = 将相关性分数降序排列后计算DCG
        3. NDCG = DCG / IDCG

        相关性分档：0=不相关, 1=部分相关, 2=高度相关

        Args:
            relevance_scores: 对每个文档的相关性分档列表(0/1/2)

        Returns:
            NDCG值，0.0-1.0之间
        """
        if not relevance_scores:
            return 0.0

        dcg = 0.0
        for i, score in enumerate(relevance_scores):
            dcg += score / math.log2(i + 2)

        ideal_scores = sorted(relevance_scores, reverse=True)
        idcg = 0.0
        for i, score in enumerate(ideal_scores):
            idcg += score / math.log2(i + 2)

        if idcg == 0:
            return 0.0

        return round(dcg / idcg, 4)

    def _score_based_judge_and_score(
        self,
        results: List[Dict[str, Any]],
    ) -> tuple:
        """
        基于检索score的相关性判断+分档评分 - 零LLM调用

        原理：检索score本身就是向量余弦相似度，已经是相关性信号，
        无需LLM重新判断。

        映射规则：
        - score >= RELEVANCE_SCORE_THRESHOLD(0.5) → relevant=True
        - score >= SCORE_GRADE_HIGH(0.7) → grade=2（高度相关）
        - score >= SCORE_GRADE_PARTIAL(0.4) → grade=1（部分相关）
        - score < SCORE_GRADE_PARTIAL → grade=0（不相关）

        Args:
            results: 检索结果列表，每个结果需包含score字段

        Returns:
            (relevance_judgments, relevance_scores) 元组
        """
        if not results:
            return [], []

        judgments = []
        scores = []
        for result in results:
            score = result.get("score", 0.0)
            if isinstance(score, str):
                try:
                    score = float(score)
                except (ValueError, TypeError):
                    score = 0.0

            is_relevant = score >= self.RELEVANCE_SCORE_THRESHOLD
            judgments.append(is_relevant)

            if score >= self.SCORE_GRADE_HIGH:
                grade = 2
            elif score >= self.SCORE_GRADE_PARTIAL:
                grade = 1
            else:
                grade = 0
            scores.append(grade)

        return judgments, scores

    def _compute_token_coverage_recall(
        self,
        query: str,
        results: List[Dict[str, Any]],
    ) -> float:
        """
        基于关键词覆盖的Recall@K估算 - 零LLM调用

        原理：
        1. 从查询中提取关键词（去停用词，保留有意义的词）
        2. 检查每个关键词是否在检索结果中出现
        3. Recall = 被覆盖的关键词数 / 总关键词数

        适用于中英文混合文本，中文使用连续字符序列作为关键词，
        英文使用去停用词后的单词。

        Args:
            query: 用户查询
            results: 检索结果列表

        Returns:
            Recall@K估算值，0.0-1.0之间
        """
        if not results or not query:
            return 0.0

        key_terms = self._extract_key_terms(query)
        if not key_terms:
            return 1.0

        all_doc_text = " ".join(
            r.get("content", "") or r.get("text", "") for r in results
        )
        all_doc_text_lower = all_doc_text.lower()

        covered = 0
        for term in key_terms:
            if term.lower() in all_doc_text_lower:
                covered += 1

        return round(covered / len(key_terms), 4)

    def _extract_key_terms(self, text: str) -> List[str]:
        """
        从文本中提取关键词 - 去除停用词，保留有意义的词

        支持中英文混合文本：
        - 中文：提取连续中文字符序列（2字及以上），过滤停用词
        - 英文：提取单词（2字母及以上），过滤停用词

        Args:
            text: 输入文本

        Returns:
            关键词列表
        """
        cn_stop = {
            "的", "了", "是", "在", "有", "和", "与", "或", "不", "也",
            "都", "就", "而", "及", "等", "着", "被", "把", "让", "向",
            "从", "对", "为", "以", "这", "那", "个", "一", "些", "所",
            "其", "之", "中", "上", "下", "里", "来", "去", "到", "会",
            "能", "可", "要", "很", "最", "比", "更", "还", "再",
            "什么", "怎么", "如何", "哪", "哪个", "哪些", "为什么",
            "吗", "呢", "吧", "啊", "呀", "嗯", "没", "没有", "不是",
            "可以", "已经", "应该", "需要", "因为", "所以", "但是",
            "如果", "虽然", "不过", "而且", "或者", "以及", "关于",
        }

        en_stop = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been",
            "being", "have", "has", "had", "do", "does", "did", "will",
            "would", "could", "should", "may", "might", "shall", "can",
            "need", "dare", "ought", "used", "to", "of", "in", "for",
            "on", "with", "at", "by", "from", "as", "into", "through",
            "during", "before", "after", "above", "below", "between",
            "out", "off", "over", "under", "again", "further", "then",
            "once", "and", "but", "or", "nor", "not", "so", "yet",
            "both", "either", "neither", "each", "every", "all", "any",
            "few", "more", "most", "other", "some", "such", "no", "only",
            "own", "same", "than", "too", "very", "just", "because",
            "what", "which", "who", "whom", "this", "that", "these",
            "those", "how", "when", "where", "why", "if", "then",
        }

        terms = []

        cn_segments = re.findall(r'[\u4e00-\u9fff]+', text)
        for segment in cn_segments:
            if len(segment) >= 2:
                if segment not in cn_stop:
                    terms.append(segment)
            elif segment not in cn_stop:
                pass

        en_words = re.findall(r'[a-zA-Z]+', text.lower())
        for word in en_words:
            if word not in en_stop and len(word) > 1:
                terms.append(word)

        seen = set()
        unique_terms = []
        for t in terms:
            if t not in seen:
                seen.add(t)
                unique_terms.append(t)

        return unique_terms

    def _batch_judge_and_score(
        self,
        query: str,
        results: List[Dict[str, Any]],
    ) -> tuple:
        """
        批量相关性判断+分档评分 - 一次LLM调用同时产出两个结果

        将K个文档一次性发送给LLM，要求同时返回：
        - relevant: 是否相关（用于Precision@K、MRR）
        - score: 相关性分档0/1/2（用于NDCG）

        LLM调用次数：1次（优化前K次+K次=2K次）

        Args:
            query: 用户查询
            results: 检索结果列表

        Returns:
            (relevance_judgments, relevance_scores) 元组
        """
        if not results:
            return [], []

        if self._llm is None:
            logger.warning("LLM不可用，无法判断相关性，使用默认值")
            return [True] * len(results), [1] * len(results)

        docs_text = ""
        for i, result in enumerate(results):
            content = result.get("content", "") or result.get("text", "")
            truncated = content[:500] if content else "(空文档)"
            docs_text += f"[文档{i + 1}]: {truncated}\n"

        prompt = None
        pm = get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "evaluation.retrieval_metrics",
                    {"query": query, "docs_text": docs_text, "doc_count": len(results)},
                    variant="batch_judge_and_score",
                )
            except Exception as e:
                logger.warning("PromptManager render failed for batch_judge_and_score: %s", str(e))

        if not prompt:
            prompt = (
                f"对以下{len(results)}个文档与用户查询的相关性进行评估。\n\n"
                f"用户查询: {query}\n\n"
                f"{docs_text}\n"
                f"评估标准：\n"
                f"- relevant: 该文档是否包含与查询直接相关的信息（true/false）\n"
                f"- score: 相关性分档（0=不相关, 1=部分相关, 2=高度相关）\n\n"
                f"严格按以下JSON格式回复，不要输出其他内容：\n"
                f'{{"documents": [{{"index": 1, "relevant": true/false, "score": 0/1/2}}, ...]}}'
            )

        try:
            result = self._llm.chat(
                [{"role": "user", "content": prompt}], temperature=0.1
            )
            response_content = result.get("content", "") if isinstance(result, dict) else str(result)
            return self._parse_batch_judge_and_score(response_content, len(results))
        except Exception as e:
            logger.warning("批量相关性评估失败: %s", str(e))
            return [True] * len(results), [1] * len(results)

    def _batch_recall_evaluate(
        self,
        query: str,
        results: List[Dict[str, Any]],
    ) -> float:
        """
        批量Recall评估 - 一次LLM调用同时提取关键信息点并检查覆盖

        将"提取关键信息点"和"检查覆盖"合并为一次LLM调用，
        LLM先列出关键信息点，再判断每个信息点是否被检索结果覆盖。

        LLM调用次数：1次（优化前2次）

        Args:
            query: 用户查询
            results: 检索结果列表

        Returns:
            Recall@K值，0.0-1.0之间
        """
        if not results or not query:
            return 0.0

        if self._llm is None:
            logger.warning("LLM不可用，无法计算Recall@K")
            return 0.0

        context_text = "\n".join(
            f"[文档{i + 1}]: {(r.get('content', '') or r.get('text', ''))[:500]}"
            for i, r in enumerate(results)
        )

        prompt = None
        pm = get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "evaluation.retrieval_metrics",
                    {"query": query, "context_text": context_text},
                    variant="batch_recall_evaluate",
                )
            except Exception as e:
                logger.warning("PromptManager render failed for batch_recall_evaluate: %s", str(e))

        if not prompt:
            prompt = (
                f"评估检索结果对用户问题的信息覆盖程度。\n\n"
                f"用户问题: {query}\n\n"
                f"检索结果:\n{context_text}\n\n"
                f"请完成以下两步评估：\n"
                f"1. 列出回答该问题需要涉及的3-8个关键信息点\n"
                f"2. 判断每个信息点是否被检索结果覆盖\n\n"
                f"判断标准：\n"
                f"- 覆盖(covered=true)：检索结果中包含能支撑该信息点的具体内容\n"
                f"- 未覆盖(covered=false)：检索结果中没有与该信息点相关的内容\n\n"
                f"严格按以下JSON格式回复，不要输出其他内容：\n"
                f'{{"key_points": [{{"point": "信息点描述", "covered": true/false}}, ...]}}'
            )

        try:
            result = self._llm.chat(
                [{"role": "user", "content": prompt}], temperature=0.1
            )
            response_content = result.get("content", "") if isinstance(result, dict) else str(result)
            return self._parse_batch_recall(response_content)
        except Exception as e:
            logger.warning("批量Recall评估失败: %s", str(e))
            return 0.0

    @staticmethod
    def _cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
        """计算两个向量的余弦相似度，复用公共工具函数"""
        from app.utils.helpers import cosine_similarity
        return cosine_similarity(vec_a, vec_b)

    @staticmethod
    def _parse_batch_judge_and_score(
        content: str,
        expected_count: int,
    ) -> tuple:
        """
        解析批量相关性判断+分档评分的LLM回复

        期望格式：
        {"documents": [{"index": 1, "relevant": true, "score": 2}, ...]}

        Args:
            content: LLM回复内容
            expected_count: 期望的文档数量

        Returns:
            (relevance_judgments, relevance_scores) 元组
        """
        try:
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                documents = parsed.get("documents", [])

                if documents and isinstance(documents, list):
                    judgments = [True] * expected_count
                    scores = [1] * expected_count

                    for doc in documents:
                        if not isinstance(doc, dict):
                            continue
                        idx = doc.get("index", 0)
                        if isinstance(idx, str):
                            idx = int(idx) if idx.isdigit() else 0
                        idx = int(idx) - 1

                        if 0 <= idx < expected_count:
                            relevant = doc.get("relevant", True)
                            if isinstance(relevant, str):
                                relevant = relevant.lower() in ("true", "yes", "1")
                            judgments[idx] = bool(relevant)

                            score = doc.get("score", 1)
                            scores[idx] = max(0, min(2, int(score)))

                    return judgments, scores

        except (json.JSONDecodeError, ValueError) as e:
            logger.warning("解析批量相关性评估结果失败: %s", str(e))

        return [True] * expected_count, [1] * expected_count

    @staticmethod
    def _parse_batch_recall(content: str) -> float:
        """
        解析批量Recall评估的LLM回复

        期望格式：
        {"key_points": [{"point": "信息点描述", "covered": true}, ...]}

        Args:
            content: LLM回复内容

        Returns:
            Recall值，0.0-1.0之间
        """
        try:
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                key_points = parsed.get("key_points", [])

                if key_points and isinstance(key_points, list):
                    total = len(key_points)
                    covered = 0
                    for kp in key_points:
                        if isinstance(kp, dict):
                            is_covered = kp.get("covered", False)
                            if isinstance(is_covered, str):
                                is_covered = is_covered.lower() in ("true", "yes", "1")
                            if is_covered:
                                covered += 1
                        elif isinstance(kp, str):
                            covered += 1

                    if total > 0:
                        return round(covered / total, 4)

        except (json.JSONDecodeError, ValueError) as e:
            logger.warning("解析批量Recall评估结果失败: %s", str(e))

        return 0.0
