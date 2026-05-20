"""
检索质量反馈模块 - 将检索评估指标转化为检索策略调整建议

核心思路：
    检索评估指标（冗余率、Precision@K、Recall@K、MRR、NDCG）产出后，
    不应仅作为数据展示，而应反馈到检索策略中动态优化后续检索。

反馈闭环：
    检索评估 → 诊断问题 → 生成调整建议 → 应用到检索器 → 下次检索效果改善

诊断逻辑：
    - 冗余率过高(>0.3) → 建议增加去重力度、降低top_k
    - Precision@K过低(<0.5) → 建议提高相关性阈值、增强查询改写
    - Recall@K过低(<0.4) → 建议增加top_k、启用多路检索、扩展查询
    - MRR过低(<0.3) → 建议调整重排序策略、优化融合权重
    - NDCG过低(<0.4) → 建议优化排序质量、调整RRF参数
"""

from typing import Any, Dict, List, Optional

from app.utils.logger import logger


class RetrievalQualityFeedback:
    """
    检索质量反馈 - 将检索评估指标转化为检索策略调整建议

    使用方式：
        feedback = RetrievalQualityFeedback()
        result = feedback.analyze(
            query="什么是机器学习",
            retrieval_metrics={"redundancy_rate": 0.4, "precision@5": 0.3, ...},
            sources=[{"source": "vector", "score": 0.8}, ...],
        )
        # result = {
        #     "diagnosis": {"redundancy_high": True, "precision_low": True, ...},
        #     "suggestions": [
        #         {"type": "increase_dedup", "detail": "冗余率0.4超过阈值0.3，建议增加去重力度"},
        #         ...
        #     ],
        #     "weight_adjustments": {"vector": -0.05, "bm25": +0.05},
        #     "parameter_adjustments": {"top_k": 8, "relevance_threshold": 0.6},
        # }
    """

    REDUNDANCY_THRESHOLD = 0.3
    PRECISION_THRESHOLD = 0.5
    RECALL_THRESHOLD = 0.4
    MRR_THRESHOLD = 0.3
    NDCG_THRESHOLD = 0.4

    WEIGHT_ADJUSTMENT_STEP = 0.05
    TOP_K_INCREASE_STEP = 3
    RELEVANCE_THRESHOLD_STEP = 0.05

    def analyze(
        self,
        query: str,
        retrieval_metrics: Dict[str, Any],
        sources: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        分析检索评估指标，生成策略调整建议

        Args:
            query: 用户查询
            retrieval_metrics: 检索评估指标字典
            sources: 检索结果来源列表

        Returns:
            包含诊断、建议、权重调整和参数调整的字典
        """
        diagnosis = self._diagnose(retrieval_metrics)
        suggestions = self._generate_suggestions(diagnosis, retrieval_metrics)
        weight_adjustments = self._compute_weight_adjustments(
            diagnosis, retrieval_metrics, sources
        )
        parameter_adjustments = self._compute_parameter_adjustments(
            diagnosis, retrieval_metrics
        )

        result = {
            "diagnosis": diagnosis,
            "suggestions": suggestions,
            "weight_adjustments": weight_adjustments,
            "parameter_adjustments": parameter_adjustments,
        }

        if any(diagnosis.values()):
            logger.info(
                "检索质量反馈: query=%s, diagnosis=%s, adjustments=%s",
                query[:50], diagnosis, {**weight_adjustments, **parameter_adjustments},
            )

        return result

    def _diagnose(self, metrics: Dict[str, Any]) -> Dict[str, bool]:
        """
        诊断检索质量问题

        逐项检查各指标是否低于/超过阈值，返回问题标记
        """
        redundancy_rate = self._extract_metric(metrics, "redundancy_rate")
        precision = self._extract_metric(metrics, "precision@")
        recall = self._extract_metric(metrics, "recall@")
        mrr = metrics.get("mrr", 0.0)
        ndcg = metrics.get("ndcg", 0.0)

        if isinstance(mrr, str):
            try:
                mrr = float(mrr)
            except (ValueError, TypeError):
                mrr = 0.0
        if isinstance(ndcg, str):
            try:
                ndcg = float(ndcg)
            except (ValueError, TypeError):
                ndcg = 0.0

        return {
            "redundancy_high": redundancy_rate > self.REDUNDANCY_THRESHOLD,
            "precision_low": precision < self.PRECISION_THRESHOLD,
            "recall_low": recall < self.RECALL_THRESHOLD,
            "mrr_low": mrr < self.MRR_THRESHOLD,
            "ndcg_low": ndcg < self.NDCG_THRESHOLD,
        }

    def _generate_suggestions(
        self,
        diagnosis: Dict[str, bool],
        metrics: Dict[str, Any],
    ) -> List[Dict[str, str]]:
        """
        根据诊断结果生成具体调整建议
        """
        suggestions = []

        if diagnosis.get("redundancy_high"):
            rate = self._extract_metric(metrics, "redundancy_rate")
            suggestions.append({
                "type": "increase_dedup",
                "detail": f"冗余率{rate:.2f}超过阈值{self.REDUNDANCY_THRESHOLD}，"
                          f"建议增加去重力度或降低top_k",
            })

        if diagnosis.get("precision_low"):
            precision = self._extract_metric(metrics, "precision@")
            suggestions.append({
                "type": "improve_precision",
                "detail": f"Precision@K={precision:.2f}低于阈值{self.PRECISION_THRESHOLD}，"
                          f"建议提高相关性阈值或增强查询改写",
            })

        if diagnosis.get("recall_low"):
            recall = self._extract_metric(metrics, "recall@")
            suggestions.append({
                "type": "improve_recall",
                "detail": f"Recall@K={recall:.2f}低于阈值{self.RECALL_THRESHOLD}，"
                          f"建议增加top_k或启用查询扩展",
            })

        if diagnosis.get("mrr_low"):
            mrr = metrics.get("mrr", 0.0)
            if isinstance(mrr, str):
                try:
                    mrr = float(mrr)
                except (ValueError, TypeError):
                    mrr = 0.0
            suggestions.append({
                "type": "improve_mrr",
                "detail": f"MRR={mrr:.2f}低于阈值{self.MRR_THRESHOLD}，"
                          f"建议调整重排序策略或优化融合权重",
            })

        if diagnosis.get("ndcg_low"):
            ndcg = metrics.get("ndcg", 0.0)
            if isinstance(ndcg, str):
                try:
                    ndcg = float(ndcg)
                except (ValueError, TypeError):
                    ndcg = 0.0
            suggestions.append({
                "type": "improve_ndcg",
                "detail": f"NDCG={ndcg:.2f}低于阈值{self.NDCG_THRESHOLD}，"
                          f"建议优化排序质量或调整RRF参数",
            })

        return suggestions

    def _compute_weight_adjustments(
        self,
        diagnosis: Dict[str, bool],
        metrics: Dict[str, Any],
        sources: Optional[List[Dict[str, Any]]],
    ) -> Dict[str, float]:
        """
        根据诊断结果计算权重调整量

        调整逻辑：
        - Precision低 + 向量来源占比高 → 降低向量权重，提升BM25权重
        - Recall低 + BM25来源占比高 → 降低BM25权重，提升向量权重
        - 冗余率高 + 单一来源占比高 → 降低该来源权重，提升其他来源
        - MRR低 → 提升重排序权重（通过调整主检索权重间接实现）
        """
        adjustments = {}

        if not sources:
            return adjustments

        source_counts = {}
        total = len(sources)
        for s in sources:
            src = s.get("source", "unknown")
            if isinstance(src, str):
                for known in ["vector", "bm25", "kg", "graphrag"]:
                    if known in src:
                        src = known
                        break
            source_counts[src] = source_counts.get(src, 0) + 1

        vector_ratio = source_counts.get("vector", 0) / total if total > 0 else 0
        bm25_ratio = source_counts.get("bm25", 0) / total if total > 0 else 0

        step = self.WEIGHT_ADJUSTMENT_STEP

        if diagnosis.get("precision_low") and vector_ratio > 0.6:
            adjustments["vector"] = -step
            adjustments["bm25"] = +step

        if diagnosis.get("recall_low") and bm25_ratio > 0.6:
            adjustments["bm25"] = -step
            adjustments["vector"] = +step

        if diagnosis.get("redundancy_high"):
            dominant_source = max(source_counts, key=source_counts.get)
            if source_counts[dominant_source] / total > 0.7:
                adjustments[dominant_source] = adjustments.get(dominant_source, 0) - step * 0.5
                for other in ["vector", "bm25", "kg", "graphrag"]:
                    if other != dominant_source and other not in adjustments:
                        adjustments[other] = +step * 0.5 / 3

        if diagnosis.get("mrr_low"):
            adjustments["vector"] = adjustments.get("vector", 0) + step * 0.3
            adjustments["kg"] = adjustments.get("kg", 0) + step * 0.2

        return adjustments

    def _compute_parameter_adjustments(
        self,
        diagnosis: Dict[str, bool],
        metrics: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        根据诊断结果计算检索参数调整建议

        调整逻辑：
        - Recall低 → 建议增加top_k
        - Precision低 → 建议提高相关性阈值
        - 冗余率高 → 建议启用严格去重
        """
        adjustments = {}

        if diagnosis.get("recall_low"):
            adjustments["top_k_increase"] = self.TOP_K_INCREASE_STEP
            adjustments["enable_query_expansion"] = True

        if diagnosis.get("precision_low"):
            adjustments["relevance_threshold_increase"] = self.RELEVANCE_THRESHOLD_STEP
            adjustments["enable_rerank"] = True

        if diagnosis.get("redundancy_high"):
            adjustments["enable_strict_dedup"] = True

        return adjustments

    @staticmethod
    def _extract_metric(metrics: Dict[str, Any], key_prefix: str) -> float:
        """
        从指标字典中提取指标值

        支持精确匹配和前缀匹配（如precision@5中的precision@）
        """
        if key_prefix in metrics:
            val = metrics[key_prefix]
            try:
                return float(val)
            except (ValueError, TypeError):
                return 0.0

        for key, val in metrics.items():
            if key.startswith(key_prefix):
                try:
                    return float(val)
                except (ValueError, TypeError):
                    return 0.0

        return 0.0

    def apply_to_adaptive_learner(
        self,
        feedback_result: Dict[str, Any],
        knowledge_base_id: str,
    ) -> bool:
        """
        将反馈结果应用到自适应权重学习器

        将检索质量反馈转化为对自适应学习器的正/负反馈信号，
        影响后续检索的权重分配。通过公开接口apply_quality_adjustments操作，
        避免直接修改私有属性。

        Args:
            feedback_result: analyze方法的返回结果
            knowledge_base_id: 知识库ID

        Returns:
            是否成功应用
        """
        try:
            from app.core.adaptive_weight_learner import AdaptiveWeightLearner

            learner = AdaptiveWeightLearner.get_instance()
            if learner is None:
                return False

            diagnosis = feedback_result.get("diagnosis", {})
            weight_adjustments = feedback_result.get("weight_adjustments", {})

            if not weight_adjustments:
                return True

            has_quality_issue = any(diagnosis.values())
            if not has_quality_issue:
                return True

            return learner.apply_quality_adjustments(
                weight_adjustments=weight_adjustments,
                knowledge_base_id=knowledge_base_id,
            )

        except Exception as e:
            logger.warning("应用检索质量反馈到自适应学习器失败: %s", str(e))
            return False
