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
        """
        初始化自适应权重学习器
        
        设置初始状态并尝试从Redis加载之前保存的权重。
        这是单例模式的标准初始化方法，确保服务只被初始化一次。
        """
        # Redis客户端实例，用于持久化存储权重数据
        self._redis_client = None
        # 标记Redis是否可用，如果不可用则使用内存缓冲
        self._available = False
        # Beta分布的alpha参数，表示正反馈的累积量
        # alpha越大，表示该检索源的历史表现越好
        self._alpha = dict(DEFAULT_ALPHA)
        # Beta分布的beta参数，表示负反馈的累积量
        # beta越大，表示该检索源的历史表现越差
        self._beta = dict(DEFAULT_BETA)
        # 当前计算出的归一化权重，是实际使用的权重值
        self._current_weights = dict(DEFAULT_WEIGHTS)
        # 当Redis不可用时，临时存储反馈记录的内存缓冲区
        # 最多保留50条记录，避免内存占用过大
        self._feedback_buffer: List[Dict[str, Any]] = []
        # 上次更新权重的时间戳，用于控制更新频率
        self._last_update_time = 0
        # 权重更新的最小时间间隔（秒），默认1小时
        # 防止频繁更新导致权重不稳定
        self._update_interval = 3600
        # 学习率，控制每次反馈对权重的影响程度
        # 较小的值使权重变化更平滑，避免剧烈波动
        self._learning_rate = 0.1
        # 初始化Redis连接
        self._init_redis()
        # 从Redis加载之前保存的权重（如果存在）
        self._load_weights()

    def _init_redis(self) -> None:
        """
        初始化Redis连接，用于权重的持久化存储
        
        尝试两种方式连接Redis：
        1. 优先使用REDIS_URL配置（Flask应用配置或环境变量）
        2. 降级使用独立的REDIS_HOST、REDIS_PORT等环境变量
        
        如果连接成功，设置_available为True；否则设为False，
        后续操作会使用内存缓冲作为降级方案。
        """
        try:
            # 导入Redis客户端库
            import redis as redis_lib

            # 首先尝试从Flask配置或环境变量获取完整的Redis URL
            redis_url = self._get_redis_url()
            if redis_url:
                # 如果有完整的URL，直接使用该URL创建连接
                # decode_responses=True确保返回字符串而非字节
                self._redis_client = redis_lib.from_url(
                    redis_url, decode_responses=True,
                )
                # 通过ping测试连接是否有效
                self._redis_client.ping()
                self._available = True
            else:
                # 如果没有完整URL，使用独立的环境变量构建连接
                import os
                # 从环境变量读取Redis连接参数，提供默认值
                redis_host = os.environ.get("REDIS_HOST", "localhost")
                redis_port = int(os.environ.get("REDIS_PORT", "6379"))
                redis_db = int(os.environ.get("REDIS_DB", "0"))
                redis_password = os.environ.get("REDIS_PASSWORD", "")

                # 构建连接参数字典
                kwargs = {
                    "host": redis_host,
                    "port": redis_port,
                    "db": redis_db,
                    "decode_responses": True,
                }
                # 如果设置了密码，添加到连接参数中
                if redis_password:
                    kwargs["password"] = redis_password

                # 使用参数创建Redis连接
                self._redis_client = redis_lib.Redis(**kwargs)
                # 测试连接
                self._redis_client.ping()
                self._available = True
        except Exception as e:
            # 如果任何步骤失败，记录警告并标记Redis不可用
            # 系统会降级使用内存缓冲，不影响核心功能
            logger.warning("AdaptiveWeightLearner Redis unavailable: %s", str(e))
            self._available = False

    @staticmethod
    def _get_redis_url() -> Optional[str]:
        """
        获取Redis连接URL
        
        按优先级尝试获取Redis URL：
        1. Flask应用的config中的REDIS_URL配置项
        2. 环境变量中的REDIS_URL
        
        Returns:
            Redis URL字符串，如果都不存在则返回None
        """
        try:
            # 尝试从Flask当前应用的配置中获取
            # 如果在Flask应用上下文外调用会抛出RuntimeError
            from flask import current_app
            return current_app.config.get("REDIS_URL")
        except RuntimeError:
            # 不在Flask应用上下文中，继续尝试环境变量
            pass
        # 从环境变量获取Redis URL
        import os
        return os.environ.get("REDIS_URL")

    def _load_weights(self) -> None:
        """
        从Redis加载之前持久化的权重数据
        
        在系统启动时调用，恢复之前学习到的权重状态。
        如果Redis不可用或没有保存的数据，保持默认值不变。
        
        加载的数据包括：
        - alpha和beta参数：贝叶斯更新的累积统计量
        - weights：最后计算的归一化权重
        """
        # 如果Redis不可用或客户端未初始化，直接返回
        if not self._available or not self._redis_client:
            return

        try:
            # 从Redis获取保存的权重数据
            data = self._redis_client.get(REDIS_KEY_WEIGHTS)
            if data:
                # 解析JSON数据
                weights_data = json.loads(data)
                # 恢复alpha参数（正反馈累积量）
                self._alpha = weights_data.get("alpha", self._alpha)
                # 恢复beta参数（负反馈累积量）
                self._beta = weights_data.get("beta", self._beta)
                # 恢复归一化后的权重值
                self._current_weights = weights_data.get("weights", self._current_weights)
                # 记录加载成功日志
                logger.info("Adaptive weights loaded from Redis: %s", self._current_weights)
        except Exception as e:
            # 如果加载失败，记录警告但继续使用默认值
            # 这样即使数据损坏也不会影响系统运行
            logger.warning("Failed to load adaptive weights: %s", str(e))

    def _save_weights(self) -> None:
        """
        将当前权重数据持久化到Redis
        
        在以下情况调用：
        1. 收到用户反馈后更新权重
        2. 批量更新权重后
        3. 重置权重后
        
        保存的数据包含完整的贝叶斯参数和当前权重，
        确保系统重启后能恢复到最新状态。
        """
        # 如果Redis不可用或客户端未初始化，无法保存
        if not self._available or not self._redis_client:
            return

        try:
            # 构建要保存的数据结构
            data = {
                # alpha参数：各检索源的正反馈累积量
                "alpha": self._alpha,
                # beta参数：各检索源的负反馈累积量
                "beta": self._beta,
                # 当前归一化后的权重值
                "weights": self._current_weights,
                # 更新时间戳，用于调试和监控
                "updated_at": time.time(),
            }
            # 将数据序列化为JSON并保存到Redis
            # ensure_ascii=False确保中文等非ASCII字符正确保存
            self._redis_client.set(REDIS_KEY_WEIGHTS, json.dumps(data, ensure_ascii=False))
        except Exception as e:
            # 保存失败只记录警告，不影响系统运行
            # 下次成功时会覆盖旧数据
            logger.warning("Failed to save adaptive weights: %s", str(e))

    def record_retrieval(
        self,
        query: str,
        knowledge_base_id: str,
        sources: List[str],
        result_ids: List[str],
    ) -> str:
        """
        记录一次检索操作中各路检索源的贡献情况
        
        这个方法在每次执行检索后被调用，记录哪些检索源参与了这次检索，
        以及每个源贡献了多少结果。这些记录会与后续的用户反馈关联，
        用于分析各检索源的质量。
        
        Args:
            query: 用户的查询文本，用于生成唯一的检索记录ID
            knowledge_base_id: 知识库ID，标识检索发生在哪个知识库
            sources: 检索结果的来源列表，例如["vector", "bm25", "vector"]
                    表示第一个结果来自向量检索，第二个来自BM25，第三个来自向量检索
            result_ids: 各检索结果的唯一ID列表，长度应与sources相同
        
        Returns:
            生成的检索记录ID，这个ID会被传递给record_feedback方法，
            用于将用户反馈与具体的检索操作关联起来
        """
        # 生成唯一的检索记录ID
        # 格式：ret_{时间戳毫秒}_{查询哈希的后4位}
        # 时间戳保证大致唯一，哈希增加随机性避免冲突
        retrieval_id = f"ret_{int(time.time() * 1000)}_{hash(query) % 10000}"

        # 统计每个检索源在这次检索中贡献的结果数量
        # 例如：如果sources=["vector", "bm25", "vector"]
        # 则source_contribution={"vector": 2, "bm25": 1, "kg": 0, "graphrag": 0}
        source_contribution = {}
        for s in RETRIEVAL_SOURCES:
            # 使用count方法统计每个源在列表中出现的次数
            source_contribution[s] = sources.count(s)

        # 构建检索记录数据结构
        record = {
            # 唯一的检索记录ID
            "retrieval_id": retrieval_id,
            # 用户查询（截断到100字符，避免存储过长文本）
            "query": query[:100],
            # 知识库ID，用于区分不同知识库的检索表现
            "knowledge_base_id": knowledge_base_id,
            # 各检索源的贡献统计
            "source_contribution": source_contribution,
            # 本次检索返回的总结果数
            "total_results": len(result_ids),
            # 检索发生的时间戳，用于时间序列分析
            "timestamp": time.time(),
        }

        # 尝试将记录保存到Redis
        if self._available and self._redis_client:
            try:
                # 使用lpush将记录添加到Redis列表的头部（最新记录在前）
                # JSON序列化确保数据结构完整保存
                self._redis_client.lpush(
                    REDIS_KEY_FEEDBACK,
                    json.dumps(record, ensure_ascii=False),
                )
                # 使用ltrim限制列表长度最多10000条记录
                # 保留索引0-9999的记录，超出部分自动删除
                # 这防止Redis中积累过多历史数据占用内存
                self._redis_client.ltrim(REDIS_KEY_FEEDBACK, 0, 9999)
            except Exception as e:
                # 如果保存到Redis失败，记录警告但不中断流程
                logger.warning("Failed to record retrieval: %s", str(e))
        else:
            # Redis不可用时，将记录保存到内存缓冲区
            self._feedback_buffer.append(record)
            # 如果缓冲区超过100条，只保留最新的50条
            # 这是一种简单的内存管理策略，防止内存泄漏
            if len(self._feedback_buffer) > 100:
                self._feedback_buffer = self._feedback_buffer[-50:]

        # 返回检索记录ID，供后续关联用户反馈使用
        return retrieval_id

    def record_feedback(
        self,
        message_id: str,
        feedback: str,
        retrieval_sources: Optional[str] = None,
    ) -> None:
        """
        记录用户对检索结果的反馈，并立即更新权重
        
        这是核心的学习入口，当用户点赞或踩某个回答时调用。
        根据反馈类型和涉及的检索源，使用贝叶斯更新调整权重。
        
        Args:
            message_id: 消息的唯一ID，用于日志记录和追踪
            feedback: 反馈类型，支持多种表示方式：
                     - 正面反馈："positive", "like", "up", "1", "true"
                     - 负面反馈：其他任何值（通常是"negative"）
            retrieval_sources: 可选的JSON字符串，表示参与这次检索的来源列表
                              如果为空，则对所有检索源进行均匀更新
        """
        # 判断反馈是否为正面反馈
        # 支持多种常见的正面反馈表示方式，提高兼容性
        is_positive = feedback in ("positive", "like", "up", "1", "true")

        # 解析检索来源列表
        source_list = []
        if retrieval_sources:
            try:
                # 尝试将JSON字符串解析为Python列表
                # 例如：'["vector", "bm25"]' -> ["vector", "bm25"]
                source_list = json.loads(retrieval_sources)
            except (json.JSONDecodeError, TypeError):
                # 如果解析失败（JSON格式错误或类型不对），保持空列表
                # 这确保即使数据有问题也不会导致程序崩溃
                pass

        # 根据是否有检索来源信息，选择不同的更新策略
        if not source_list:
            # 情况1：没有来源信息，对所有检索源进行均匀更新
            # 这种情况发生在无法确定哪些检索源参与了这次检索时
            self._update_uniform(is_positive)
        else:
            # 情况2：有明确的来源信息，进行定向更新
            # 对被采纳的检索源给予更强的奖励/惩罚
            # 对未被采纳的检索源给予较弱的影响
            self._update_by_sources(source_list, is_positive)

        # 重新计算归一化权重
        # 贝叶斯更新修改了alpha/beta，需要重新计算实际使用的权重值
        self._normalize_weights()
        # 将更新后的权重持久化到Redis
        self._save_weights()

        # 记录日志，便于监控和调试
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
        应用基于检索质量评估的权重调整
        
        这个方法与record_feedback不同，它接收的是自动评估产生的权重调整量，
        而不是用户的显式反馈。例如，通过分析检索结果的相关性、多样性等指标，
        自动计算出各检索源应该获得多少权重调整。
        
        正的adjustment会增加alpha（提升该源的权重），
        负的adjustment会增加beta（降低该源的权重）。
        
        Args:
            weight_adjustments: 各检索源的权重调整量字典
                               例如：{"vector": +0.1, "bm25": -0.05}
                               表示向量检索应该增加权重，BM25应该减少权重
            knowledge_base_id: 知识库ID，用于日志记录
        
        Returns:
            总是返回True，表示调整已应用（即使输入为空也视为成功）
        """
        # 如果没有提供调整量，直接返回成功
        if not weight_adjustments:
            return True

        # 遍历每个检索源的调整量
        for source, delta in weight_adjustments.items():
            # 只处理已知的检索源，忽略未知来源
            if source not in RETRIEVAL_SOURCES:
                continue
            
            # 根据调整量的正负，决定更新alpha还是beta
            if delta > 0:
                # 正调整：增加alpha，表示该源表现良好
                # 乘以2是为了放大调整效果，使自动评估的影响更明显
                self._alpha[source] = self._alpha.get(source, 1.0) + abs(delta) * 2
            elif delta < 0:
                # 负调整：增加beta，表示该源表现不佳
                # 同样乘以2放大效果
                self._beta[source] = self._beta.get(source, 1.0) + abs(delta) * 2

        # 重新计算归一化权重
        self._normalize_weights()
        # 持久化到Redis
        self._save_weights()

        # 记录日志，包含知识库ID、调整量和最终权重
        logger.info(
            "Quality adjustments applied: kb=%s, adjustments=%s, weights=%s",
            knowledge_base_id, weight_adjustments, self._current_weights,
        )
        return True

    def _update_uniform(self, is_positive: bool) -> None:
        """
        无来源信息时的均匀更新策略
        
        当无法确定哪些检索源参与了这次检索时，对所有检索源进行相同的更新。
        这是一种保守的策略，确保即使信息不完整也能进行学习。
        
        Args:
            is_positive: 是否为正面反馈
                        True: 所有源的alpha增加（认为都表现好）
                        False: 所有源的beta增加（认为都表现差）
        """
        # 使用学习率作为更新步长
        # 较小的学习率使权重变化更平滑
        delta = self._learning_rate
        
        # 对所有已知的检索源进行相同的更新
        for source in RETRIEVAL_SOURCES:
            if is_positive:
                # 正面反馈：增加alpha，提高该源的期望权重
                self._alpha[source] += delta
            else:
                # 负面反馈：增加beta，降低该源的期望权重
                self._beta[source] += delta

    def _update_by_sources(self, source_list: List[str], is_positive: bool) -> None:
        """
        基于明确来源信息的定向更新策略
        
        当知道哪些检索源参与了这次检索时，对不同来源进行差异化更新：
        - 被采纳的源（在source_list中）：给予较强的奖励或惩罚
        - 未被采纳的源（不在source_list中）：给予较弱的影响
        
        这种策略鼓励系统更多地使用表现好的检索源，同时逐渐淘汰表现差的源。
        
        Args:
            source_list: 参与这次检索的源列表，例如["vector", "bm25"]
            is_positive: 是否为正面反馈
        """
        # 基础更新步长
        delta = self._learning_rate
        # 将列表转换为集合，提高查找效率（O(1) vs O(n)）
        source_set = set(source_list)

        # 遍历所有已知的检索源
        for source in RETRIEVAL_SOURCES:
            if source in source_set:
                # 情况1：该源参与了这次检索（被采纳）
                # 给予2倍的学习率，强调这次反馈的重要性
                if is_positive:
                    # 正面反馈：大幅增加alpha，强烈鼓励使用该源
                    self._alpha[source] += delta * 2
                else:
                    # 负面反馈：大幅增加beta，强烈 discourage 使用该源
                    self._beta[source] += delta * 2
            else:
                # 情况2：该源未参与这次检索（未被采纳）
                # 给予0.1倍的弱影响，进行微调
                if is_positive:
                    # 正面反馈但未被采纳：轻微增加beta
                    # 含义：虽然整体结果是好的，但这个源没被用到，
                    #      可能说明它不是最优选择
                    self._beta[source] += delta * 0.1
                else:
                    # 负面反馈且未被采纳：轻微增加alpha
                    # 含义：虽然整体结果不好，但这个源没被用到，
                    #      也许用它会有不同的结果，所以轻微鼓励
                    self._alpha[source] += delta * 0.1

    def _normalize_weights(self) -> None:
        """
        基于Beta分布计算并归一化权重
        
        这是将贝叶斯参数（alpha/beta）转换为实际使用权重的关键步骤。
        
        Beta分布的期望值公式：E[X] = alpha / (alpha + beta)
        这个值范围在0-1之间，表示该检索源的“成功率”或“质量评分”。
        
        然后对所有源的原始权重进行归一化，使总和为1，
        这样就可以作为概率分布用于加权融合检索结果。
        """
        # 第一步：计算每个源的原始权重（Beta分布的期望值）
        raw_weights = {}
        for source in RETRIEVAL_SOURCES:
            # 获取alpha和beta参数，确保至少为0.01避免除零错误
            # max函数防止参数异常导致的数值问题
            alpha = max(self._alpha.get(source, 1.0), 0.01)
            beta = max(self._beta.get(source, 1.0), 0.01)
            # Beta分布期望值：alpha / (alpha + beta)
            # 值越接近1表示该源质量越好，越接近0表示质量越差
            raw_weights[source] = alpha / (alpha + beta)

        # 第二步：归一化，使所有权重之和为1
        total = sum(raw_weights.values())
        if total > 0:
            # 正常情况：将每个原始权重除以总和
            # round到4位小数，避免浮点数精度问题
            for source in RETRIEVAL_SOURCES:
                self._current_weights[source] = round(raw_weights[source] / total, 4)
        else:
            # 异常情况：如果总和为0（理论上不可能，因为alpha/beta >= 0.01）
            # 回退到默认权重，确保系统不会崩溃
            self._current_weights = dict(DEFAULT_WEIGHTS)

    def get_weights(self, query: str = "", use_graphrag: bool = True) -> Dict[str, float]:
        """
        获取当前最优权重，结合动态权重和自适应学习权重
        
        这是外部调用的主要接口，返回最终用于检索融合的权重。
        权重计算采用混合策略：
        1. 基础权重：基于查询类型的动态权重（由DeepFusionRetriever计算）
        2. 自适应修正：基于历史反馈学习的权重调整
        3. 混合比例：30%自适应权重 + 70%动态权重
        
        这种设计既保持了基于规则的稳定性，又引入了数据驱动的适应性。
        
        Args:
            query: 用户查询文本，用于计算基于查询类型的动态权重
                  例如：包含“定义”、“是什么”的查询会增加知识图谱的权重
            use_graphrag: 是否启用GraphRAG检索
                         如果为False，graphrag的权重会被分配到其它源
        
        Returns:
            归一化后的权重字典，例如：
            {"vector": 0.45, "bm25": 0.25, "kg": 0.15, "graphrag": 0.15}
            所有值之和为1.0
        """
        # 导入深度融合检索器，用于获取基于查询类型的动态权重
        from app.core.deep_fusion_retriever import DeepFusionRetriever

        # 第一步：获取基础动态权重
        # 这部分权重基于查询内容分析，例如：
        # - 事实性问题增加向量检索权重
        # - 概念性问题增加知识图谱权重
        # - 复杂推理问题增加GraphRAG权重
        base_weights = DeepFusionRetriever._get_dynamic_weights(query, use_graphrag)

        # 第二步：计算自适应修正因子
        # 修正因子 = 当前学习权重 / 默认权重
        # 如果学习权重 > 默认权重，因子 > 1，表示应该增强该源
        # 如果学习权重 < 默认权重，因子 < 1，表示应该减弱该源
        adaptive_factor = {}
        for source in RETRIEVAL_SOURCES:
            # 获取当前通过学习得到的权重
            adaptive = self._current_weights.get(source, 1.0)
            # 获取该源的默认权重作为基准
            default = DEFAULT_WEIGHTS.get(source, 1.0)
            # 计算修正因子，防止除零
            adaptive_factor[source] = adaptive / default if default > 0 else 1.0

        # 第三步：混合动态权重和自适应权重
        blended = {}
        # 混合比例：30%来自自适应学习，70%来自动态规则
        # 这个比例平衡了稳定性和适应性
        blend_ratio = 0.3
        for source in RETRIEVAL_SOURCES:
            # 获取该源的基础动态权重
            base = base_weights.get(source, 0.25)
            # 获取自适应修正因子
            factor = adaptive_factor.get(source, 1.0)
            # 混合公式：base * (1 - ratio + ratio * factor)
            # 当factor=1时（学习权重=默认权重），结果=base（完全使用动态权重）
            # 当factor>1时，结果>base（增强该源）
            # 当factor<1时，结果<base（减弱该源）
            blended[source] = round(base * (1 - blend_ratio + blend_ratio * factor), 4)

        # 第四步：再次归一化，确保权重之和为1
        # 因为混合操作可能改变总和
        total = sum(blended.values())
        if total > 0:
            for source in blended:
                blended[source] = round(blended[source] / total, 4)

        # 返回最终的混合权重
        return blended

    def update_weights(self) -> Dict[str, Any]:
        """
        基于累积反馈批量更新权重（定时任务调用）
        
        这个方法设计为由定时任务（如Celery beat）周期性调用，
        用于批量处理积累的反馈数据并进行权重更新。
        
        注意：当前实现中，record_feedback已经实时更新了权重，
        所以这个方法主要用于：
        1. 检查是否需要更新（基于时间间隔）
        2. 强制重新归一化和保存权重
        3. 返回统计信息用于监控
        
        Returns:
            包含更新状态和统计信息的字典：
            - status: "updated"表示已更新，"skipped"表示跳过
            - current_weights: 当前权重
            - alpha/beta: 贝叶斯参数
            - feedback_count: 处理的反馈记录数
            - reason: 如果跳过，说明跳过原因
        """
        # 获取当前时间戳
        now = time.time()
        
        # 检查是否达到更新间隔
        # 如果距离上次更新不足_update_interval秒，跳过本次更新
        # 这防止过于频繁的批量更新，节省资源
        if now - self._last_update_time < self._update_interval:
            return {
                "status": "skipped",
                "reason": "update_interval_not_reached",
                "current_weights": self._current_weights,
            }

        # 统计Redis中的反馈记录数量（仅用于日志和监控）
        feedback_count = 0
        if self._available and self._redis_client:
            try:
                # 获取Redis中存储的所有反馈记录
                # lrange(0, -1)获取列表中的所有元素
                records = self._redis_client.lrange(REDIS_KEY_FEEDBACK, 0, -1)
                feedback_count = len(records)
            except Exception as e:
                # 读取失败只记录警告，不影响权重更新
                logger.warning("Failed to read feedback records: %s", str(e))

        # 重新计算归一化权重
        # 虽然record_feedback已经实时更新，但这里确保一致性
        self._normalize_weights()
        # 持久化到Redis
        self._save_weights()
        # 更新最后更新时间戳
        self._last_update_time = now

        # 记录日志，包含更新后的权重和处理的反馈数量
        logger.info("Adaptive weights updated: %s (based on %d feedback records)", self._current_weights, feedback_count)

        # 返回详细的统计信息，供监控系统使用
        return {
            "status": "updated",
            "current_weights": self._current_weights,
            "alpha": self._alpha,
            "beta": self._beta,
            "feedback_count": feedback_count,
        }

    def get_stats(self) -> Dict[str, Any]:
        """
        获取权重学习器的完整统计信息
        
        这个方法用于监控、调试和管理界面展示。
        返回的信息包括当前状态、历史数据和配置参数。
        
        Returns:
            包含以下信息的字典：
            - current_weights: 当前正在使用的归一化权重
            - default_weights: 默认权重配置（用于对比）
            - alpha: 当前各源的alpha参数（正反馈累积）
            - beta: 当前各源的beta参数（负反馈累积）
            - default_alpha: 默认的alpha参数
            - default_beta: 默认的beta参数
            - redis_available: Redis是否可用
            - feedback_buffer_size: 内存缓冲区中的记录数
            - last_update_time: 上次更新的时间戳
        """
        return {
            # 当前实际使用的权重（归一化后）
            "current_weights": self._current_weights,
            # 默认权重配置，用于对比查看学习带来的变化
            "default_weights": dict(DEFAULT_WEIGHTS),
            # 当前的alpha参数，反映各源的正反馈累积
            "alpha": self._alpha,
            # 当前的beta参数，反映各源的负反馈累积
            "beta": self._beta,
            # 默认的alpha参数，用于对比
            "default_alpha": dict(DEFAULT_ALPHA),
            # 默认的beta参数，用于对比
            "default_beta": dict(DEFAULT_BETA),
            # Redis连接状态，用于诊断持久化问题
            "redis_available": self._available,
            # 内存缓冲区大小，如果很大说明Redis可能有问题
            "feedback_buffer_size": len(self._feedback_buffer),
            # 上次更新的时间戳，用于计算更新频率
            "last_update_time": self._last_update_time,
        }

    def reset_weights(self) -> None:
        """
        重置所有权重为默认值
        
        这个方法用于：
        1. 管理员手动重置学习结果
        2. 检测到权重异常时自动恢复
        3. A/B测试时切换到对照组
        
        重置后，所有贝叶斯参数（alpha/beta）回到初始值，
        之前的学习历史被清除，系统从头开始学习。
        """
        # 恢复alpha参数为默认值
        self._alpha = dict(DEFAULT_ALPHA)
        # 恢复beta参数为默认值
        self._beta = dict(DEFAULT_BETA)
        # 恢复归一化权重为默认值
        self._current_weights = dict(DEFAULT_WEIGHTS)
        # 将重置后的权重持久化到Redis
        # 确保重启后仍然是默认值
        self._save_weights()
        # 记录日志，便于追踪重置操作
        logger.info("Adaptive weights reset to defaults")
    