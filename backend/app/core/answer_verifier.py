"""
答案验证引擎 - 声明级忠实度检测与三层验证

================================================================================
模块概述
================================================================================
本模块实现了一个声明级（Claim-level）的答案验证引擎，用于检测AI生成答案中的幻觉内容。
核心思想是将答案拆分为多个独立的声明（Claim），然后逐条验证每个声明是否被检索到的上下文所支持。

================================================================================
为什么需要声明级验证？
================================================================================
传统的RAG评估往往使用粗粒度的语义相似度作为代理指标，例如：
- 答案与上下文的整体相似度
- 答案与查询的相关性

但这种方式存在明显缺陷：
1. 无法定位具体哪些内容是幻觉
2. 整体相似度高不代表每个细节都正确
3. 无法给出可操作的纠正建议

声明级验证的优势：
1. 精确定位：可以指出具体哪句话是幻觉
2. 可解释性：每个声明都有验证证据和理由
3. 可操作：可以根据验证结果触发重生成、人工审核等动作

================================================================================
三层验证架构（成本递增、精度递增）
================================================================================
Tier0（零成本）：关键词幻觉嫌疑检测
    - 原理：检测答案中是否包含"根据我的知识"、"一般来说"等典型幻觉触发词
    - 特点：无需任何外部调用，纯规则匹配，速度极快
    - 适用：快速筛查，但可能误判

Tier1（零LLM调用）：基于Embedding的声明-上下文匹配
    - 原理：计算每个声明与上下文各部分的语义相似度（余弦相似度）
    - 判定规则：
        * 相似度 >= 0.55 → 声明被上下文支持
        * 相似度 < 0.35  → 声明可能是幻觉
        * 0.35 <= 相似度 < 0.55 → 待定，需要更精准验证
    - 特点：需要Embedding调用，但不需要LLM，成本较低
    - 适用：大多数场景的默认选择

Tier2（LLM调用）：仅对Tier1中可疑声明做LLM精准验证
    - 原理：将可疑声明批量发送给LLM，要求逐条判断是否被上下文支持
    - 特点：需要LLM调用，成本最高但精度最高
    - 优化：只对Tier1判定为可疑的声明调用，而非全部声明，控制Token消耗
    - 适用：对答案质量要求极高的场景

================================================================================
闭环设计
================================================================================
验证结果 → 准确性评分（faithfulness/hallucination_rate）→ 纠正动作

纠正动作级别：
- "pass": 忠实度高，无需处理
- "flag_for_review": 幻觉率中等，标记人工审核
- "regenerate": 幻觉率高，触发重生成
- "block_and_alert": 幻觉率极高，阻止输出并告警

================================================================================
使用示例
================================================================================
    from app.core.answer_verifier import AnswerVerifier

    verifier = AnswerVerifier()

    # 基础验证（默认Tier1，零LLM调用）
    result = verifier.verify(
        query="什么是机器学习",
        answer="机器学习是AI的分支，发明于1990年",
        context="机器学习是人工智能的一个分支，概念最早可追溯到1950年代",
    )

    # 高精度验证（启用Tier2，对可疑声明调用LLM）
    result = verifier.verify(
        query="什么是机器学习",
        answer="机器学习是AI的分支，发明于1990年",
        context="机器学习是人工智能的一个分支，概念最早可追溯到1950年代",
        max_tier="tier2",
    )

    # 返回结果示例
    # {
    #     "faithfulness": 0.5,           # 忠实度：被支持的声明占比
    #     "hallucination_rate": 0.5,     # 幻觉率：不被支持的声明占比
    #     "supported_count": 1,           # 被支持的声明数量
    #     "unsupported_count": 1,         # 不被支持的声明数量
    #     "uncertain_count": 0,           # 待定的声明数量
    #     "total_claims": 2,              # 声明总数
    #     "claims": [...],                # 每个声明的详细验证结果
    #     "action": "flag_for_review",    # 建议的纠正动作
    #     "unsupported_claims": [...],    # 不被支持的声明列表
    # }
"""

import json
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from app.utils.logger import logger


def _get_embedding_manager():
    """
    获取EmbeddingManager单例实例

    EmbeddingManager用于将文本转换为向量表示，
    是Tier1验证的核心依赖，用于计算声明与上下文的语义相似度。

    Returns:
        EmbeddingManager实例，获取失败返回None
    """
    try:
        from app.core.embedding_manager import EmbeddingManager
        return EmbeddingManager.get_instance()
    except Exception as e:
        logger.warning("Failed to get EmbeddingManager: %s", str(e))
        return None


def _get_llm_client():
    """
    获取LLMClient单例实例

    LLMClient用于Tier2验证，将可疑声明发送给大语言模型进行精准判断。
    仅在启用Tier2验证且存在可疑声明时才会调用。

    Returns:
        LLMClient实例，获取失败返回None
    """
    try:
        from app.core.llm_client import LLMClient
        return LLMClient.get_instance()
    except Exception as e:
        logger.warning("Failed to get LLMClient: %s", str(e))
        return None


from app.utils.helpers import get_prompt_manager


class Claim:
    """
    声明类 - 答案中可独立验证的事实断言

    一个声明是答案中的一个原子信息单元，可以被独立验证是否被上下文支持。
    例如答案"机器学习是AI的分支，发明于1990年"可以拆分为两个声明：
    - 声明1: "机器学习是AI的分支"
    - 声明2: "发明于1990年"

    每个声明经过验证后会记录：
    - 是否被上下文支持（supported）
    - 验证置信度（confidence）
    - 验证层级（verification_tier）
    - 支持证据（evidence）
    - 判断理由（reason）

    Attributes:
        text: 声明的文本内容
        index: 声明在答案中的序号（从0开始）
        supported: 是否被上下文支持（True/False/None待定）
        confidence: 验证置信度（0.0~1.0）
        verification_tier: 验证层级（"tier0"/"tier1"/"tier2"）
        evidence: 支持该声明的上下文片段
        reason: 验证判断的理由
    """

    def __init__(self, text: str, index: int):
        """
        初始化声明对象

        Args:
            text: 声明的文本内容
            index: 声明在答案中的序号
        """
        self.text = text
        self.index = index
        # supported为None表示尚未验证或验证结果不确定
        self.supported: Optional[bool] = None
        # confidence初始为0，经过验证后更新
        self.confidence: float = 0.0
        # verification_tier记录该声明是在哪个验证层级被最终判定
        self.verification_tier: str = ""
        # evidence记录支持该声明的上下文片段（仅当supported=True时有值）
        self.evidence: str = ""
        # reason记录验证判断的理由，便于人工审核和理解
        self.reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """
        将声明对象转换为字典格式，便于JSON序列化和日志记录

        Returns:
            包含声明所有属性的字典
        """
        return {
            "index": self.index,
            "text": self.text,
            "supported": self.supported,
            "confidence": round(self.confidence, 4),
            "verification_tier": self.verification_tier,
            "evidence": self.evidence,
            "reason": self.reason,
        }


class AnswerVerifier:
    """
    答案验证引擎 - 声明级忠实度检测

    本类是答案验证的核心入口，提供verify()方法执行完整的验证流程。

    验证流程：
    1. 边界检查：空答案、空上下文直接返回
    2. 整体相关性检测：计算答案与上下文的整体语义相似度
    3. 声明提取：将答案拆分为多个独立声明
    4. Tier0验证：关键词幻觉嫌疑检测
    5. Tier1验证：Embedding语义相似度匹配（可选）
    6. Tier2验证：LLM精准验证（可选，仅对可疑声明）
    7. 结果聚合：计算忠实度、幻觉率，决定纠正动作

    类属性（配置常量）：
        HALLUCINATION_KEYWORDS: 幻觉嫌疑关键词列表
        MIN_CLAIM_LENGTH: 声明最小长度，过短的片段不作为声明
        EMBEDDING_SIMILARITY_THRESHOLD: Embedding相似度阈值，高于此值判定为支持
        EMBEDDING_SUSPICIOUS_THRESHOLD: Embedding可疑阈值，低于此值判定为幻觉
        HALLUCINATION_RATE_ALERT: 幻觉率告警阈值
        HALLUCINATION_RATE_CRITICAL: 幻觉率严重阈值
        OVERALL_RELEVANCE_THRESHOLD: 整体相关性阈值
    """

    # 幻觉嫌疑关键词列表
    # 这些词通常出现在LLM使用自身知识而非上下文回答时
    # 例如："根据我的知识"暗示答案可能来自LLM的预训练知识而非检索上下文
    HALLUCINATION_KEYWORDS = [
        "根据我的知识", "一般来说", "通常情况下", "据我所知",
        "众所周知", "一般认为", "可以说",
    ]

    # 声明拆分模式（目前未使用，保留扩展）
    CLAIM_SPLIT_PATTERNS = [
        r'[。！？；\n]',
        r'[,，]',
    ]

    # 声明最小长度：小于6个字符的片段通常不是完整的事实陈述
    MIN_CLAIM_LENGTH = 6

    # Embedding相似度阈值：高于0.55判定为声明被上下文支持
    # 该阈值经过调优，平衡精确率和召回率
    EMBEDDING_SIMILARITY_THRESHOLD = 0.55

    # Embedding可疑阈值：低于0.35判定为声明可能是幻觉
    # 介于0.35和0.55之间的声明需要Tier2进一步验证
    EMBEDDING_SUSPICIOUS_THRESHOLD = 0.35

    # 幻觉率告警阈值：超过30%触发"regenerate"动作
    HALLUCINATION_RATE_ALERT = 0.3

    # 幻觉率严重阈值：超过60%触发"block_and_alert"动作
    HALLUCINATION_RATE_CRITICAL = 0.6

    # 整体相关性阈值：答案与上下文整体相似度低于0.4时提升幻觉率
    OVERALL_RELEVANCE_THRESHOLD = 0.4

    def verify(
        self,
        query: str,
        answer: str,
        context: str,
        max_tier: str = "tier1",
    ) -> Dict[str, Any]:
        """
        执行声明级答案验证 - 主入口方法

        验证流程：
        1. 边界检查：空答案或空上下文直接返回错误结果
        2. 整体相关性检测：计算答案与上下文的语义相似度
        3. 声明提取：将答案拆分为多个独立声明
        4. 分层验证：按Tier0 → Tier1 → Tier2顺序验证
        5. 结果聚合：计算忠实度、幻觉率，决定纠正动作

        Args:
            query: 用户查询，用于Tier2验证时的上下文理解
            answer: AI生成的答案，将被拆分为多个声明进行验证
            context: 检索到的上下文，作为验证声明的依据
            max_tier: 最高验证层级，控制验证深度和成本
                - "tier0": 仅关键词检测，零成本但精度低
                - "tier1": 关键词 + Embedding（默认），零LLM调用，平衡成本和精度
                - "tier2": 关键词 + Embedding + LLM精准验证，成本最高但精度最高

        Returns:
            验证结果字典，包含以下字段：
            - faithfulness: 忠实度（被支持的声明占比，0.0~1.0）
            - hallucination_rate: 幻觉率（不被支持的声明占比，0.0~1.0）
            - supported_count: 被支持的声明数量
            - unsupported_count: 不被支持的声明数量
            - uncertain_count: 待定的声明数量
            - total_claims: 声明总数
            - claims: 每个声明的详细验证结果列表
            - action: 建议的纠正动作（"pass"/"flag_for_review"/"regenerate"/"block_and_alert"）
            - unsupported_claims: 不被支持的声明列表
            - overall_relevance: 答案与上下文的整体相关性（可选）
        """
        # 边界检查：空答案直接返回，避免后续处理异常
        if not answer or not answer.strip():
            return self._empty_result("empty_answer")

        # 边界检查：无上下文时无法验证，应标记为高幻觉风险
        # 因为LLM在无检索依据时可能自由发挥生成幻觉
        if not context or not context.strip():
            return self._empty_result("no_context")

        # 整体相关性检测：计算答案与上下文的语义相似度
        # 这是一个补充检测，用于捕获声明级验证可能遗漏的情况
        # 例如：LLM用自身知识补充大量内容，虽然每个声明可能被"部分支持"，但答案整体偏离了检索内容
        overall_relevance = self._check_overall_relevance(answer, context)

        # 声明提取：将答案拆分为多个独立声明
        claims = self._extract_claims(answer)
        if not claims:
            return self._empty_result("no_claims")

        # Tier0验证：关键词幻觉嫌疑检测（零成本，必须执行）
        self._verify_tier0(claims, answer)

        # Tier1验证：Embedding语义相似度匹配（可选，默认执行）
        # 仅对Tier0未明确判定的声明进行验证
        if max_tier in ("tier1", "tier2"):
            self._verify_tier1(claims, context)

        # Tier2验证：LLM精准验证（可选，仅对可疑声明调用）
        # 只对Tier1判定为可疑（supported=False或confidence较低）的声明调用LLM
        # 这样可以在保证精度的同时控制Token消耗
        if max_tier == "tier2":
            # 筛选需要Tier2验证的声明：
            # 1. Tier1已判定为不支持（supported=False）
            # 2. Tier1判定不确定且置信度较低（supported=None且confidence < 0.55）
            suspicious_claims = [c for c in claims if c.supported is False or (c.supported is None and c.confidence < self.EMBEDDING_SIMILARITY_THRESHOLD)]
            if suspicious_claims:
                self._verify_tier2(suspicious_claims, context, query)

        # 聚合验证结果：计算忠实度、幻觉率，决定纠正动作
        result = self._aggregate_results(claims, query, answer, context)

        # 整体相关性不足时的后处理
        # 如果答案整体与上下文不相关，即使声明级验证通过，也应提升幻觉率
        # 这是为了防止LLM用自身知识生成与检索内容无关的答案
        if overall_relevance < self.OVERALL_RELEVANCE_THRESHOLD:
            original_rate = result.get("hallucination_rate", 0.0)
            # 调整后的幻觉率 = max(原幻觉率, 1 - 整体相关性)
            # 例如：整体相关性0.3，则幻觉率至少为0.7
            adjusted_rate = max(original_rate, 1.0 - overall_relevance)
            result["hallucination_rate"] = round(adjusted_rate, 4)
            result["overall_relevance"] = round(overall_relevance, 4)

            # 根据调整后的幻觉率重新决定动作
            if adjusted_rate >= self.HALLUCINATION_RATE_CRITICAL:
                result["action"] = "block_and_alert"
            elif adjusted_rate >= self.HALLUCINATION_RATE_ALERT:
                result["action"] = "regenerate"

            logger.info(
                "Overall relevance check: relevance=%.3f, adjusted hallucination_rate=%.3f (original=%.3f), action=%s",
                overall_relevance, adjusted_rate, original_rate, result["action"],
            )
        else:
            result["overall_relevance"] = round(overall_relevance, 4)

        return result

    def _check_overall_relevance(self, answer: str, context: str) -> float:
        """
        检测答案与上下文的整体语义相关性

        为什么需要整体相关性检测？
        声明级验证可能遗漏一种情况：LLM用自身知识补充大量内容，
        虽然每个声明可能被上下文"部分支持"，但答案整体偏离了检索内容。

        例如：
        - 上下文：机器学习是AI的分支
        - 答案：机器学习是AI的分支，Python是最流行的编程语言，TensorFlow是主流框架

        声明级验证可能判定第一个声明被支持，但后两个声明来自LLM自身知识。
        整体相关性检测可以捕获这种情况。

        实现原理：
        1. 将答案和上下文分别截取前500字符（控制Embedding成本）
        2. 分别计算Embedding向量
        3. 计算两个向量的余弦相似度

        Args:
            answer: AI生成的答案
            context: 检索上下文

        Returns:
            整体相关性分数（0.0~1.0），越高表示答案越依赖上下文
            如果EmbeddingManager不可用，默认返回1.0（信任声明级验证）
        """
        embedding_mgr = _get_embedding_manager()
        if embedding_mgr is None:
            # Embedding不可用时，默认返回1.0，信任声明级验证结果
            return 1.0

        try:
            # 截取前500字符进行Embedding，平衡精度和成本
            answer_emb = embedding_mgr.get_embedding(answer[:500])
            context_emb = embedding_mgr.get_embedding(context[:500])

            if answer_emb is None or context_emb is None:
                return 1.0

            # 计算余弦相似度
            sim = self._cosine_similarity(answer_emb, context_emb)
            # 确保返回值在[0, 1]范围内
            return max(0.0, min(1.0, sim))
        except Exception as e:
            logger.warning("Overall relevance check failed: %s", str(e))
            # 异常时返回1.0，信任声明级验证结果
            return 1.0

    def _extract_claims(self, answer: str) -> List[Claim]:
        """
        从答案中提取声明 - 基于标点符号和语义边界拆分

        声明提取是验证流程的关键第一步，直接影响验证粒度和准确性。

        拆分策略：
        1. 第一层拆分：按句号/感叹号/问号/分号/换行拆分（句子级）
           - 这些标点通常表示语义完整的句子边界
        2. 第二层拆分：对长句按逗号进一步拆分（子句级）
           - 逗号分隔的子句可能包含独立的事实陈述
        3. 过滤：去除过短的片段（<6字符）和非事实性陈述

        为什么需要过滤非事实性陈述？
        - 疑问句（"是否..."）不是事实断言，无需验证
        - 连接词（"因此"、"所以"）是逻辑关系，不是独立事实
        - 这些内容即使验证也没有意义

        Args:
            answer: AI生成的答案

        Returns:
            声明对象列表，每个声明是答案中的一个独立事实断言
        """
        # 第一层拆分：按句子边界拆分
        # [。！？；\n] 匹配：句号、感叹号、问号、分号、换行
        sentences = re.split(r'[。！？；\n]', answer)
        sentences = [s.strip() for s in sentences if s.strip()]

        claims = []
        for sent in sentences:
            # 过滤过短的句子（<6字符通常不是完整的事实陈述）
            if len(sent) < self.MIN_CLAIM_LENGTH:
                continue

            # 过滤非事实性陈述（疑问句、连接词等）
            if self._is_non_factual(sent):
                continue

            # 第二层拆分：按逗号拆分长句
            # 判断是否需要进一步拆分
            sub_parts = re.split(r'[,，]', sent)
            if len(sub_parts) <= 1:
                # 无逗号，整个句子作为一个声明
                claims.append(Claim(text=sent, index=len(claims)))
            else:
                # 有逗号，每个子句作为独立声明
                for part in sub_parts:
                    part = part.strip()
                    # 同样需要过滤过短和非事实性的子句
                    if len(part) >= self.MIN_CLAIM_LENGTH and not self._is_non_factual(part):
                        claims.append(Claim(text=part, index=len(claims)))

        return claims

    def _is_non_factual(self, text: str) -> bool:
        """
        判断文本是否为非事实性陈述

        非事实性陈述包括：
        - 疑问句开头（"是否"、"怎么样"、"如何"）
        - 纯语气词（"吗"、"呢"、"吧"、"啊"）
        - 连接词开头（"因此"、"所以"、"但是"、"不过"、"而且"）
        - 列表序号（"1."、"2、"）

        这些内容不是独立的事实断言，无需验证是否被上下文支持。

        Args:
            text: 待判断的文本

        Returns:
            True表示是非事实性陈述，应过滤掉
            False表示是事实性陈述，需要验证
        """
        non_factual_patterns = [
            r'^是否',
            r'^怎么样',
            r'^如何',
            r'^吗$',
            r'^呢$',
            r'^吧$',
            r'^啊$',
            r'^呀$',
            r'^嗯$',
            r'^因此',
            r'^所以',
            r'^但是',
            r'^不过',
            r'^而且',
            r'^\d+[\.、]',
            r'^\s*$',
        ]
        for pattern in non_factual_patterns:
            if re.match(pattern, text):
                return True
        return False

    def _verify_tier0(self, claims: List[Claim], answer: str) -> None:
        """
        Tier0验证 - 关键词幻觉嫌疑检测（零成本）

        原理：
        当LLM使用自身知识而非检索上下文回答时，往往会使用一些典型表达：
        - "根据我的知识"：明确表示来自预训练知识
        - "一般来说"、"通常情况下"：表示泛化回答，可能不针对具体上下文
        - "据我所知"、"众所周知"：表示来自LLM内部知识

        检测策略：
        1. 检查整个答案是否包含幻觉关键词
        2. 检查每个声明是否包含幻觉关键词
        3. 根据检测结果设置声明的初步状态

        判定规则：
        - 声明包含幻觉关键词 → supported=False, confidence=0.2
        - 答案整体含幻觉关键词但声明不含 → supported=None, confidence=0.3（待进一步验证）
        - 都不含 → supported=None, confidence=0.5（待进一步验证）

        特点：
        - 零成本：无需任何外部调用
        - 快速：纯字符串匹配
        - 可能误判：幻觉关键词不一定代表幻觉，需要后续验证确认

        Args:
            claims: 声明列表，会被原地修改
            answer: 完整答案，用于检测整体幻觉关键词
        """
        # 检查答案整体是否包含幻觉关键词
        has_hallucination_keyword = any(kw in answer for kw in self.HALLUCINATION_KEYWORDS)

        for claim in claims:
            # 检查声明是否包含幻觉关键词
            claim_hallucination = any(kw in claim.text for kw in self.HALLUCINATION_KEYWORDS)

            if claim_hallucination:
                # 声明本身包含幻觉关键词，判定为不支持
                claim.supported = False
                claim.confidence = 0.2
                claim.verification_tier = "tier0"
                claim.reason = "包含幻觉嫌疑关键词"
            elif has_hallucination_keyword:
                # 答案整体含幻觉关键词，但该声明不含，需要进一步验证
                claim.supported = None
                claim.confidence = 0.3
                claim.verification_tier = "tier0"
                claim.reason = "答案整体含幻觉嫌疑，需进一步验证"
            else:
                # 未检测到幻觉关键词，需要进一步验证
                claim.supported = None
                claim.confidence = 0.5
                claim.verification_tier = "tier0"

    def _verify_tier1(self, claims: List[Claim], context: str) -> None:
        """
        Tier1验证 - 基于Embedding的声明-上下文匹配（零LLM调用）

        原理：
        使用Embedding模型将文本转换为向量，然后计算声明向量与上下文向量之间的余弦相似度。
        相似度越高，表示声明与上下文越相关，越可能被上下文支持。

        实现步骤：
        1. 将上下文按句子拆分为多个片段
        2. 对每个待验证声明计算Embedding向量
        3. 对每个上下文片段计算Embedding向量
        4. 计算每个声明与所有上下文片段的相似度，取最大值
        5. 根据相似度阈值判定声明是否被支持

        判定规则：
        - 相似度 >= 0.55 → supported=True（声明被上下文支持）
        - 相似度 < 0.35  → supported=False（声明可能是幻觉）
        - 0.35 <= 相似度 < 0.55 → supported=None（待Tier2验证）

        阈值选择说明：
        - 0.55：经过调优，高于此值通常表示语义高度相关
        - 0.35：低于此值通常表示语义无关，可能是幻觉
        - 中间值：语义部分相关，需要更精准的LLM判断

        性能优化：
        - 只对Tier0未明确判定的声明计算Embedding
        - 上下文片段限制为前10个，控制计算量
        - 文本截取前300字符，平衡精度和成本

        Args:
            claims: 声明列表，会被原地修改
            context: 检索上下文，作为验证依据
        """
        embedding_mgr = _get_embedding_manager()
        if embedding_mgr is None:
            logger.warning("EmbeddingManager不可用，跳过Tier1验证")
            return

        try:
            # 将上下文按句子拆分，便于细粒度匹配
            # 只保留长度>=10的片段，过滤掉过短的无意义片段
            context_parts = re.split(r'[。\n]', context)
            context_parts = [p.strip() for p in context_parts if len(p.strip()) >= 10]

            # 如果上下文拆分后为空，使用原始上下文的前500字符
            if not context_parts:
                context_parts = [context[:500]]

            # 计算待验证声明的Embedding
            # 只处理Tier0未明确判定的声明（supported is None）
            claim_embeddings = []
            for claim in claims:
                if claim.supported is not None:
                    # Tier0已判定，跳过
                    continue
                # 截取前300字符，控制Embedding成本
                emb = embedding_mgr.get_embedding(claim.text[:300])
                claim_embeddings.append((claim, emb))

            if not claim_embeddings:
                return

            # 计算上下文片段的Embedding
            # 限制为前10个片段，控制计算量
            context_embeddings = []
            for part in context_parts[:10]:
                emb = embedding_mgr.get_embedding(part[:300])
                context_embeddings.append(emb)

            # 对每个声明，计算与所有上下文片段的相似度，取最大值
            for claim, claim_emb in claim_embeddings:
                if claim_emb is None:
                    continue

                max_sim = 0.0
                best_evidence = ""

                # 遍历所有上下文片段，找到最相似的一个
                for i, ctx_emb in enumerate(context_embeddings):
                    if ctx_emb is None:
                        continue
                    sim = self._cosine_similarity(claim_emb, ctx_emb)
                    if sim > max_sim:
                        max_sim = sim
                        # 记录最相似的上下文片段作为证据
                        best_evidence = context_parts[i][:100] if i < len(context_parts) else ""

                # 更新声明的验证结果
                claim.confidence = max_sim
                claim.verification_tier = "tier1"

                # 根据相似度阈值判定
                if max_sim >= self.EMBEDDING_SIMILARITY_THRESHOLD:
                    # 相似度高，判定为被支持
                    claim.supported = True
                    claim.evidence = best_evidence
                    claim.reason = f"上下文相似度={max_sim:.3f} >= {self.EMBEDDING_SIMILARITY_THRESHOLD}"
                elif max_sim < self.EMBEDDING_SUSPICIOUS_THRESHOLD:
                    # 相似度低，判定为可能是幻觉
                    claim.supported = False
                    claim.evidence = ""
                    claim.reason = f"上下文相似度={max_sim:.3f} < {self.EMBEDDING_SUSPICIOUS_THRESHOLD}，可能为幻觉"
                else:
                    # 相似度中等，待进一步验证
                    claim.supported = None
                    claim.reason = f"上下文相似度={max_sim:.3f}，待进一步验证"

        except Exception as e:
            logger.warning("Tier1 Embedding验证失败: %s", str(e))

    def _verify_tier2(
        self,
        claims: List[Claim],
        context: str,
        query: str,
    ) -> None:
        """
        Tier2验证 - LLM精准验证（仅对可疑声明调用）

        原理：
        将可疑声明批量发送给LLM，要求逐条判断是否被上下文支持。
        LLM具有更强的语义理解能力，可以处理复杂的逻辑推理和隐含信息。

        为什么只对可疑声明调用？
        - 成本控制：LLM调用成本较高，应尽量减少调用次数
        - 效率优化：Tier1已明确判定支持的声明无需再次验证
        - 批量处理：一次LLM调用处理所有可疑声明，而非逐条调用

        Prompt设计要点：
        1. 明确任务：判断声明是否被上下文支持
        2. 提供判断标准：什么是"支持"、什么是"不支持"
        3. 要求结构化输出：JSON格式，便于解析
        4. 控制上下文长度：截取前1500字符，控制Token消耗

        Args:
            claims: 可疑声明列表（Tier1判定为不支持或不确定的声明）
            context: 检索上下文
            query: 用户查询，用于LLM理解上下文
        """
        llm = _get_llm_client()
        if llm is None:
            logger.warning("LLM不可用，跳过Tier2验证")
            return

        # 构建声明列表文本
        claims_text = "\n".join(
            f"[声明{c.index + 1}]: {c.text}" for c in claims
        )

        # 构建验证Prompt
        prompt = (
            f"判断以下声明是否被给定的上下文所支持。\n\n"
            f"上下文: {context[:1500]}\n\n"
            f"声明列表:\n{claims_text}\n\n"
            f"判断标准：\n"
            f"- supported=true: 声明中的信息可以直接从上下文中找到或推导出来\n"
            f"- supported=false: 声明中的信息在上下文中没有依据，属于编造或幻觉\n\n"
            f"严格按以下JSON格式回复，不要输出其他内容：\n"
            f'{{"claims": [{{"index": 1, "supported": true/false, "reason": "简短理由"}}, ...]}}'
        )

        # 尝试使用PromptManager获取优化后的Prompt
        pm = get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "evaluation.answer_verifier",
                    {"context_text": context[:1500], "claims_text": claims_text, "claim_count": len(claims)},
                    variant="claim_verification",
                )
            except Exception as e:
                logger.warning("PromptManager render failed for claim_verification: %s", str(e))

        try:
            # 调用LLM进行验证
            # temperature=0.1 使用较低的温度，减少随机性，提高一致性
            result = llm.chat(
                [{"role": "user", "content": prompt}], temperature=0.1
            )
            content = result.get("content", "") if isinstance(result, dict) else str(result)
            # 解析LLM返回的JSON结果
            self._parse_tier2_result(content, claims)
        except Exception as e:
            logger.warning("Tier2 LLM验证失败: %s", str(e))

    def _parse_tier2_result(self, content: str, claims: List[Claim]) -> None:
        """
        解析Tier2 LLM验证结果

        LLM返回的JSON格式示例：
        {
            "claims": [
                {"index": 1, "supported": true, "reason": "上下文明确提到..."},
                {"index": 2, "supported": false, "reason": "上下文中没有相关信息"}
            ]
        }

        解析步骤：
        1. 从LLM返回内容中提取JSON部分
        2. 解析JSON为字典
        3. 根据index匹配对应的声明对象
        4. 更新声明的验证结果

        注意事项：
        - LLM返回的index从1开始，需要转换为从0开始
        - supported字段可能是字符串"true"/"false"，需要转换为布尔值
        - 验证结果置信度：支持时为0.9，不支持时为0.1

        Args:
            content: LLM返回的文本内容
            claims: 声明列表，会被原地修改
        """
        try:
            # 从内容中提取JSON部分
            # LLM可能在JSON前后添加额外文本，需要提取核心JSON
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                llm_claims = parsed.get("claims", [])

                # 构建声明索引映射，便于快速查找
                claim_map = {c.index: c for c in claims}

                for item in llm_claims:
                    if not isinstance(item, dict):
                        continue

                    # 获取声明索引
                    idx = item.get("index", 0)
                    if isinstance(idx, str):
                        idx = int(idx) if idx.isdigit() else 0
                    # LLM返回的index从1开始，转换为从0开始
                    idx = idx - 1

                    if idx in claim_map:
                        claim = claim_map[idx]

                        # 解析supported字段
                        supported = item.get("supported", None)
                        if isinstance(supported, str):
                            # 处理字符串形式的布尔值
                            supported = supported.lower() in ("true", "yes", "1")

                        # 更新声明验证结果
                        claim.supported = bool(supported) if supported is not None else None
                        claim.verification_tier = "tier2"
                        # LLM验证结果置信度较高
                        claim.confidence = 0.9 if claim.supported else 0.1
                        claim.reason = item.get("reason", "")

        except (json.JSONDecodeError, ValueError) as e:
            logger.warning("解析Tier2验证结果失败: %s", str(e))

    def _aggregate_results(
        self,
        claims: List[Claim],
        query: str,
        answer: str,
        context: str,
    ) -> Dict[str, Any]:
        """
        聚合声明验证结果，计算忠实度和幻觉率

        聚合逻辑：
        1. 统计各状态的声明数量：支持、不支持、待定
        2. 计算忠实度 = 支持声明数 / 总声明数
        3. 计算幻觉率 = 不支持声明数 / 总声明数
        4. 根据幻觉率决定纠正动作

        忠实度vs幻觉率：
        - 忠实度：衡量答案有多少内容是基于上下文的
        - 幻觉率：衡量答案有多少内容是编造的
        - 注意：忠实度 + 幻觉率 不一定等于1，因为还有"待定"状态

        Args:
            claims: 已验证的声明列表
            query: 用户查询（当前未使用，保留扩展）
            answer: AI生成的答案（当前未使用，保留扩展）
            context: 检索上下文（当前未使用，保留扩展）

        Returns:
            聚合后的验证结果字典
        """
        total = len(claims)

        # 统计各状态的声明数量
        supported = sum(1 for c in claims if c.supported is True)
        unsupported = sum(1 for c in claims if c.supported is False)
        uncertain = sum(1 for c in claims if c.supported is None)

        # 计算忠实度和幻觉率
        faithfulness = supported / total if total > 0 else 0.0
        hallucination_rate = unsupported / total if total > 0 else 0.0

        # 根据验证结果决定纠正动作
        action = self._determine_action(faithfulness, hallucination_rate, uncertain)

        return {
            "faithfulness": round(faithfulness, 4),
            "hallucination_rate": round(hallucination_rate, 4),
            "supported_count": supported,
            "unsupported_count": unsupported,
            "uncertain_count": uncertain,
            "total_claims": total,
            "claims": [c.to_dict() for c in claims],
            "action": action,
            "unsupported_claims": [c.to_dict() for c in claims if c.supported is False],
        }

    def _determine_action(
        self,
        faithfulness: float,
        hallucination_rate: float,
        uncertain_count: int,
    ) -> str:
        """
        根据验证结果决定纠正动作

        动作级别（按严重程度递增）：
        - "pass": 忠实度高，无需处理
          条件：幻觉率 = 0 且无待定声明
        - "flag_for_review": 幻觉率中等，标记人工审核
          条件：幻觉率 > 0 或有待定声明
        - "regenerate": 幻觉率高，触发重生成
          条件：幻觉率 >= 30%
        - "block_and_alert": 幻觉率极高，阻止输出并告警
          条件：幻觉率 >= 60%

        设计思路：
        - 幻觉率 < 30%：可接受，标记审核即可
        - 幻觉率 30%~60%：需要重生成，尝试获得更好的答案
        - 幻觉率 >= 60%：答案质量太差，应阻止输出避免误导用户

        Args:
            faithfulness: 忠实度（当前未使用，保留扩展）
            hallucination_rate: 幻觉率
            uncertain_count: 待定声明数量

        Returns:
            纠正动作字符串
        """
        if hallucination_rate >= self.HALLUCINATION_RATE_CRITICAL:
            return "block_and_alert"
        if hallucination_rate >= self.HALLUCINATION_RATE_ALERT:
            return "regenerate"
        if hallucination_rate > 0.0 or uncertain_count > 0:
            return "flag_for_review"
        return "pass"

    @staticmethod
    def _cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
        """
        计算两个向量的余弦相似度

        余弦相似度衡量两个向量的方向相似程度，值域为[-1, 1]。
        在文本Embedding场景中，通常为[0, 1]，因为文本向量通常在同一个象限。

        公式：cos(θ) = (A · B) / (||A|| * ||B||)

        复用公共工具函数，避免重复实现。

        Args:
            vec_a: 向量A
            vec_b: 向量B

        Returns:
            余弦相似度（-1.0~1.0）
        """
        from app.utils.helpers import cosine_similarity
        return cosine_similarity(vec_a, vec_b)

    @staticmethod
    def _empty_result(reason: str) -> Dict[str, Any]:
        """
        返回空结果 - 边界情况处理

        当无法进行正常验证时，返回一个标准的空结果。
        不同原因有不同的处理策略：
        - "no_context"/"empty_answer"：应标记为高幻觉风险，建议阻止输出
        - "no_claims"：答案无法拆分为声明，可能是格式问题

        为什么"no_context"要标记为block_and_alert？
        因为LLM在无检索依据时可能自由发挥生成幻觉，应阻止输出避免误导用户。

        Args:
            reason: 空结果的原因（"empty_answer"/"no_context"/"no_claims"）

        Returns:
            标准的空结果字典
        """
        if reason in ("no_context", "empty_answer"):
            action = "block_and_alert"
        else:
            action = reason
        return {
            "faithfulness": 0.0,
            "hallucination_rate": 1.0 if reason in ("no_context", "empty_answer") else 0.0,
            "supported_count": 0,
            "unsupported_count": 0,
            "uncertain_count": 0,
            "total_claims": 0,
            "claims": [],
            "action": action,
            "unsupported_claims": [],
        }
