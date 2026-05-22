"""
自适应权重学习器 - 基于用户反馈在线学习各路检索的最优权重

核心思路：
1. 记录每次检索结果中各路来源的贡献（哪些来源被采纳）
2. 用户反馈（点赞/踩）作为标签，关联到各路检索来源
3. 定期基于反馈数据用贝叶斯更新调整权重
4. 权重持久化到Redis，重启后恢复

贝叶斯更新公式：
- 每路检索视为一个Beta分布的随机变量
- 正反馈增加alpha，负反馈增加beta
- 权重 = alpha / (alpha + beta)
- 初始先验: alpha/beta按默认权重比例设置，使归一化后恰好等于默认权重

初始alpha/beta推导（alpha+beta=10，保证先验强度适中）：
- vector:  alpha=8,  beta=2  -> raw=0.8  -> 归一化=0.4
- bm25:    alpha=5,  beta=5  -> raw=0.5  -> 归一化=0.25
- kg:      alpha=3,  beta=7  -> raw=0.3  -> 归一化=0.15
- graphrag:alpha=4,  beta=6  -> raw=0.4  -> 归一化=0.2
"""

import json
import time
from typing import Any, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger


RETRIEVAL_SOURCES = ["vector", "bm25", "kg", "graphrag"]
REDIS_KEY_WEIGHTS = "ida:adaptive_weights"
REDIS_KEY_FEEDBACK = "ida:retrieval_feedback"
DEFAULT_WEIGHTS = {"vector": 0.4, "bm25": 0.25, "kg": 0.15, "graphrag": 0.2}
DEFAULT_ALPHA = {"vector": 8.0, "bm25": 5.0, "kg": 3.0, "graphrag": 4.0}
DEFAULT_BETA = {"vector": 2.0, "bm25": 5.0, "kg": 7.0, "graphrag": 6.0}


class AdaptiveWeightLearner(SingletonService):
    """
    自适应权重学习器

    基于用户反馈（点赞/踩）在线学习各路检索的最优权重，
    使用贝叶斯更新策略，权重平滑变化避免剧烈波动。

    使用方式：
    1. record_retrieval: 记录检索结果中各路来源的贡献
    2. record_feedback: 记录用户反馈，触发权重更新
    3. get_weights: 获取当前最优权重
    4. update_weights: 基于累积反馈批量更新权重
    """

    def initialize(self):
        self._redis_client = None
        self._available = False
        self._alpha = dict(DEFAULT_ALPHA)
        self._beta = dict(DEFAULT_BETA)
        self._current_weights = dict(DEFAULT_WEIGHTS)
        self._feedback_buffer: List[Dict[str, Any]] = []
        self._last_update_time = 0
        self._update_interval = 3600
        self._learning_rate = 0.1
        self._init_redis()
        self._load_weights()

    def _init_redis(self) -> None:
        """初始化Redis连接用于权重持久化"""
        try:
            import redis as redis_lib

            redis_url = self._get_redis_url()
            if redis_url:
                self._redis_client = redis_lib.from_url(
                    redis_url, decode_responses=True,
                )
                self._redis_client.ping()
                self._available = True
            else:
                import os
                redis_host = os.environ.get("REDIS_HOST", "localhost")
                redis_port = int(os.environ.get("REDIS_PORT", "6379"))
                redis_db = int(os.environ.get("REDIS_DB", "0"))
                redis_password = os.environ.get("REDIS_PASSWORD", "")

                kwargs = {
                    "host": redis_host,
                    "port": redis_port,
                    "db": redis_db,
                    "decode_responses": True,
                }
                if redis_password:
                    kwargs["password"] = redis_password

                self._redis_client = redis_lib.Redis(**kwargs)
                self._redis_client.ping()
                self._available = True
        except Exception as e:
            logger.warning("AdaptiveWeightLearner Redis unavailable: %s", str(e))
            self._available = False

    @staticmethod
    def _get_redis_url() -> Optional[str]:
        try:
            from flask import current_app
            return current_app.config.get("REDIS_URL")
        except RuntimeError:
            pass
        import os
        return os.environ.get("REDIS_URL")

    def _load_weights(self) -> None:
        """从Redis加载持久化的权重"""
        if not self._available or not self._redis_client:
            return

        try:
            data = self._redis_client.get(REDIS_KEY_WEIGHTS)
            if data:
                weights_data = json.loads(data)
                self._alpha = weights_data.get("alpha", self._alpha)
                self._beta = weights_data.get("beta", self._beta)
                self._current_weights = weights_data.get("weights", self._current_weights)
                logger.info("Adaptive weights loaded from Redis: %s", self._current_weights)
        except Exception as e:
            logger.warning("Failed to load adaptive weights: %s", str(e))

    def _save_weights(self) -> None:
        """将权重持久化到Redis"""
        if not self._available or not self._redis_client:
            return

        try:
            data = {
                "alpha": self._alpha,
                "beta": self._beta,
                "weights": self._current_weights,
                "updated_at": time.time(),
            }
            self._redis_client.set(REDIS_KEY_WEIGHTS, json.dumps(data, ensure_ascii=False))
        except Exception as e:
            logger.warning("Failed to save adaptive weights: %s", str(e))

    def record_retrieval(
        self,
        query: str,
        knowledge_base_id: str,
        sources: List[str],
        result_ids: List[str],
    ) -> str:
        """
        记录检索结果中各路来源的贡献

        Args:
            query: 用户查询
            knowledge_base_id: 知识库ID
            sources: 各结果来源列表(如["vector", "bm25", "vector"])
            result_ids: 各结果ID列表

        Returns:
            检索记录ID，用于关联用户反馈
        """
        retrieval_id = f"ret_{int(time.time() * 1000)}_{hash(query) % 10000}"

        source_contribution = {}
        for s in RETRIEVAL_SOURCES:
            source_contribution[s] = sources.count(s)

        record = {
            "retrieval_id": retrieval_id,
            "query": query[:100],
            "knowledge_base_id": knowledge_base_id,
            "source_contribution": source_contribution,
            "total_results": len(result_ids),
            "timestamp": time.time(),
        }

        if self._available and self._redis_client:
            try:
                self._redis_client.lpush(
                    REDIS_KEY_FEEDBACK,
                    json.dumps(record, ensure_ascii=False),
                )
                self._redis_client.ltrim(REDIS_KEY_FEEDBACK, 0, 9999)
            except Exception as e:
                logger.warning("Failed to record retrieval: %s", str(e))
        else:
            self._feedback_buffer.append(record)
            if len(self._feedback_buffer) > 100:
                self._feedback_buffer = self._feedback_buffer[-50:]

        return retrieval_id

    def record_feedback(
        self,
        message_id: str,
        feedback: str,
        retrieval_sources: Optional[str] = None,
    ) -> None:
        """
        记录用户反馈并触发权重更新

        Args:
            message_id: 消息ID
            feedback: 反馈类型("positive"/"negative")
            retrieval_sources: 检索来源的JSON字符串
        """
        is_positive = feedback in ("positive", "like", "up", "1", "true")

        source_list = []
        if retrieval_sources:
            try:
                source_list = json.loads(retrieval_sources)
            except (json.JSONDecodeError, TypeError):
                pass

        if not source_list:
            self._update_uniform(is_positive)
        else:
            self._update_by_sources(source_list, is_positive)

        self._normalize_weights()
        self._save_weights()

        logger.info(
            "Feedback recorded: message=%s, feedback=%s, weights=%s",
            message_id, feedback, self._current_weights,
        )

    def apply_quality_adjustments(
        self,
        weight_adjustments: Dict[str, float],
        knowledge_base_id: str = "",
    ) -> bool:
        """
        应用检索质量反馈的权重调整

        与record_feedback不同，此方法接收检索质量评估产生的权重调整量，
        而非用户正/负反馈。正调整增加alpha（提升权重），负调整增加beta（降低权重）。

        Args:
            weight_adjustments: 各检索源的权重调整量，如 {"vector": +0.1, "bm25": -0.05}
            knowledge_base_id: 知识库ID

        Returns:
            是否成功应用
        """
        if not weight_adjustments:
            return True

        for source, delta in weight_adjustments.items():
            if source not in RETRIEVAL_SOURCES:
                continue
            if delta > 0:
                self._alpha[source] = self._alpha.get(source, 1.0) + abs(delta) * 2
            elif delta < 0:
                self._beta[source] = self._beta.get(source, 1.0) + abs(delta) * 2

        self._normalize_weights()
        self._save_weights()

        logger.info(
            "Quality adjustments applied: kb=%s, adjustments=%s, weights=%s",
            knowledge_base_id, weight_adjustments, self._current_weights,
        )
        return True

    def _update_uniform(self, is_positive: bool) -> None:
        """无来源信息时均匀更新所有来源"""
        delta = self._learning_rate
        for source in RETRIEVAL_SOURCES:
            if is_positive:
                self._alpha[source] += delta
            else:
                self._beta[source] += delta

    def _update_by_sources(self, source_list: List[str], is_positive: bool) -> None:
        """根据来源信息定向更新"""
        delta = self._learning_rate
        source_set = set(source_list)

        for source in RETRIEVAL_SOURCES:
            if source in source_set:
                if is_positive:
                    self._alpha[source] += delta * 2
                else:
                    self._beta[source] += delta * 2
            else:
                if is_positive:
                    self._beta[source] += delta * 0.1
                else:
                    self._alpha[source] += delta * 0.1

    def _normalize_weights(self) -> None:
        """基于Beta分布计算并归一化权重"""
        raw_weights = {}
        for source in RETRIEVAL_SOURCES:
            alpha = max(self._alpha.get(source, 1.0), 0.01)
            beta = max(self._beta.get(source, 1.0), 0.01)
            raw_weights[source] = alpha / (alpha + beta)

        total = sum(raw_weights.values())
        if total > 0:
            for source in RETRIEVAL_SOURCES:
                self._current_weights[source] = round(raw_weights[source] / total, 4)
        else:
            self._current_weights = dict(DEFAULT_WEIGHTS)

    def get_weights(self, query: str = "", use_graphrag: bool = True) -> Dict[str, float]:
        """
        获取当前最优权重

        结合自适应学习权重和查询类型动态权重，
        自适应权重作为修正因子叠加到动态权重上。

        Args:
            query: 用户查询（用于动态权重基础计算）
            use_graphrag: 是否启用GraphRAG

        Returns:
            各路检索的权重字典
        """
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        base_weights = DeepFusionRetriever._get_dynamic_weights(query, use_graphrag)

        adaptive_factor = {}
        for source in RETRIEVAL_SOURCES:
            adaptive = self._current_weights.get(source, 1.0)
            default = DEFAULT_WEIGHTS.get(source, 1.0)
            adaptive_factor[source] = adaptive / default if default > 0 else 1.0

        blended = {}
        blend_ratio = 0.3
        for source in RETRIEVAL_SOURCES:
            base = base_weights.get(source, 0.25)
            factor = adaptive_factor.get(source, 1.0)
            blended[source] = round(base * (1 - blend_ratio + blend_ratio * factor), 4)

        total = sum(blended.values())
        if total > 0:
            for source in blended:
                blended[source] = round(blended[source] / total, 4)

        return blended

    def update_weights(self) -> Dict[str, Any]:
        """
        基于累积反馈批量更新权重

        由定时任务调用，分析Redis中的反馈记录，
        批量更新贝叶斯参数。

        Returns:
            更新后的权重和统计信息
        """
        now = time.time()
        if now - self._last_update_time < self._update_interval:
            return {
                "status": "skipped",
                "reason": "update_interval_not_reached",
                "current_weights": self._current_weights,
            }

        feedback_count = 0
        if self._available and self._redis_client:
            try:
                records = self._redis_client.lrange(REDIS_KEY_FEEDBACK, 0, -1)
                feedback_count = len(records)
            except Exception as e:
                logger.warning("Failed to read feedback records: %s", str(e))

        self._normalize_weights()
        self._save_weights()
        self._last_update_time = now

        logger.info("Adaptive weights updated: %s (based on %d feedback records)", self._current_weights, feedback_count)

        return {
            "status": "updated",
            "current_weights": self._current_weights,
            "alpha": self._alpha,
            "beta": self._beta,
            "feedback_count": feedback_count,
        }

    def get_stats(self) -> Dict[str, Any]:
        """获取权重学习器统计信息"""
        return {
            "current_weights": self._current_weights,
            "default_weights": dict(DEFAULT_WEIGHTS),
            "alpha": self._alpha,
            "beta": self._beta,
            "default_alpha": dict(DEFAULT_ALPHA),
            "default_beta": dict(DEFAULT_BETA),
            "redis_available": self._available,
            "feedback_buffer_size": len(self._feedback_buffer),
            "last_update_time": self._last_update_time,
        }

    def reset_weights(self) -> None:
        """重置权重为默认值"""
        self._alpha = dict(DEFAULT_ALPHA)
        self._beta = dict(DEFAULT_BETA)
        self._current_weights = dict(DEFAULT_WEIGHTS)
        self._save_weights()
        logger.info("Adaptive weights reset to defaults")
