"""
答案验证引擎 - 声明级忠实度检测与三层验证

核心思路：
    将答案拆分为独立声明(claim)，逐条验证是否被上下文支持，
    实现声明级幻觉检测，替代粗粒度的语义相似度代理指标。

三层验证架构：
    Tier0（零成本）：关键词幻觉嫌疑检测
    Tier1（零LLM）：基于Embedding的声明-上下文匹配
    Tier2（LLM调用）：仅对Tier1中可疑声明做LLM精准验证

闭环设计：
    验证结果 → 准确性评分 → 纠正动作（重生成/人工审核/知识库补充）
"""

import json
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from app.utils.logger import logger


def _get_embedding_manager():
    """获取EmbeddingManager单例"""
    try:
        from app.core.embedding_manager import EmbeddingManager
        return EmbeddingManager.get_instance()
    except Exception as e:
        logger.warning("Failed to get EmbeddingManager: %s", str(e))
        return None


def _get_llm_client():
    """获取LLMClient单例"""
    try:
        from app.core.llm_client import LLMClient
        return LLMClient.get_instance()
    except Exception as e:
        logger.warning("Failed to get LLMClient: %s", str(e))
        return None


from app.utils.helpers import get_prompt_manager


class Claim:
    """声明 - 答案中可独立验证的事实断言"""

    def __init__(self, text: str, index: int):
        self.text = text
        self.index = index
        self.supported: Optional[bool] = None
        self.confidence: float = 0.0
        self.verification_tier: str = ""
        self.evidence: str = ""
        self.reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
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

    使用方式：
        verifier = AnswerVerifier()
        result = verifier.verify(
            query="什么是机器学习",
            answer="机器学习是AI的分支，发明于1990年",
            context="机器学习是人工智能的一个分支，概念最早可追溯到1950年代",
        )
        # result = {
        #     "faithfulness": 0.5,
        #     "hallucination_rate": 0.5,
        #     "claims": [...],
        #     "supported_count": 1,
        #     "unsupported_count": 1,
        #     "action": "flag_for_review",
        # }
    """

    HALLUCINATION_KEYWORDS = [
        "根据我的知识", "一般来说", "通常情况下", "据我所知",
        "众所周知", "一般认为", "可以说",
    ]

    CLAIM_SPLIT_PATTERNS = [
        r'[。！？；\n]',
        r'[,，]',
    ]

    MIN_CLAIM_LENGTH = 6

    EMBEDDING_SIMILARITY_THRESHOLD = 0.55
    EMBEDDING_SUSPICIOUS_THRESHOLD = 0.35

    HALLUCINATION_RATE_ALERT = 0.3
    HALLUCINATION_RATE_CRITICAL = 0.6

    OVERALL_RELEVANCE_THRESHOLD = 0.4

    def verify(
        self,
        query: str,
        answer: str,
        context: str,
        max_tier: str = "tier1",
    ) -> Dict[str, Any]:
        """
        执行声明级答案验证

        Args:
            query: 用户查询
            answer: AI生成的答案
            context: 检索上下文
            max_tier: 最高验证层级
                - "tier0": 仅关键词检测
                - "tier1": 关键词 + Embedding（默认，零LLM）
                - "tier2": 关键词 + Embedding + LLM精准验证

        Returns:
            验证结果字典，包含faithfulness/hallucination_rate/claims/action
        """
        if not answer or not answer.strip():
            return self._empty_result("empty_answer")

        if not context or not context.strip():
            return self._empty_result("no_context")

        # 整体相关性检测：答案与上下文的语义相似度
        # 如果答案整体与上下文不相关，直接判定为高幻觉率
        overall_relevance = self._check_overall_relevance(answer, context)

        claims = self._extract_claims(answer)
        if not claims:
            return self._empty_result("no_claims")

        self._verify_tier0(claims, answer)

        if max_tier in ("tier1", "tier2"):
            self._verify_tier1(claims, context)

        if max_tier == "tier2":
            suspicious_claims = [c for c in claims if c.supported is False or (c.supported is None and c.confidence < self.EMBEDDING_SIMILARITY_THRESHOLD)]
            if suspicious_claims:
                self._verify_tier2(suspicious_claims, context, query)

        result = self._aggregate_results(claims, query, answer, context)

        # 整体相关性不足时，提升幻觉率并调整动作
        if overall_relevance < self.OVERALL_RELEVANCE_THRESHOLD:
            original_rate = result.get("hallucination_rate", 0.0)
            adjusted_rate = max(original_rate, 1.0 - overall_relevance)
            result["hallucination_rate"] = round(adjusted_rate, 4)
            result["overall_relevance"] = round(overall_relevance, 4)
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

        声明级验证可能遗漏：LLM用自身知识补充大量内容，
        虽然每个声明可能被上下文"部分支持"，但答案整体偏离了检索内容。
        此方法通过Embedding计算答案与上下文的整体相似度来补充检测。

        Args:
            answer: AI生成的答案
            context: 检索上下文

        Returns:
            整体相关性分数（0.0~1.0），越高表示答案越依赖上下文
        """
        embedding_mgr = _get_embedding_manager()
        if embedding_mgr is None:
            return 1.0

        try:
            answer_emb = embedding_mgr.get_embedding(answer[:500])
            context_emb = embedding_mgr.get_embedding(context[:500])

            if answer_emb is None or context_emb is None:
                return 1.0

            sim = self._cosine_similarity(answer_emb, context_emb)
            return max(0.0, min(1.0, sim))
        except Exception as e:
            logger.warning("Overall relevance check failed: %s", str(e))
            return 1.0

    def _extract_claims(self, answer: str) -> List[Claim]:
        """
        从答案中提取声明 - 基于标点符号和语义边界拆分

        拆分策略：
        1. 优先按句号/感叹号/问号/分号/换行拆分（句子级）
        2. 过滤掉过短的片段（<6字符）
        3. 过滤掉纯疑问句和纯连接词
        """
        sentences = re.split(r'[。！？；\n]', answer)
        sentences = [s.strip() for s in sentences if s.strip()]

        claims = []
        for sent in sentences:
            if len(sent) < self.MIN_CLAIM_LENGTH:
                continue

            if self._is_non_factual(sent):
                continue

            sub_parts = re.split(r'[,，]', sent)
            if len(sub_parts) <= 1:
                claims.append(Claim(text=sent, index=len(claims)))
            else:
                for part in sub_parts:
                    part = part.strip()
                    if len(part) >= self.MIN_CLAIM_LENGTH and not self._is_non_factual(part):
                        claims.append(Claim(text=part, index=len(claims)))

        return claims

    def _is_non_factual(self, text: str) -> bool:
        """判断文本是否为非事实性陈述（疑问句、连接词等）"""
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

        检测声明中是否包含幻觉嫌疑关键词
        """
        has_hallucination_keyword = any(kw in answer for kw in self.HALLUCINATION_KEYWORDS)

        for claim in claims:
            claim_hallucination = any(kw in claim.text for kw in self.HALLUCINATION_KEYWORDS)

            if claim_hallucination:
                claim.supported = False
                claim.confidence = 0.2
                claim.verification_tier = "tier0"
                claim.reason = "包含幻觉嫌疑关键词"
            elif has_hallucination_keyword:
                claim.supported = None
                claim.confidence = 0.3
                claim.verification_tier = "tier0"
                claim.reason = "答案整体含幻觉嫌疑，需进一步验证"
            else:
                claim.supported = None
                claim.confidence = 0.5
                claim.verification_tier = "tier0"

    def _verify_tier1(self, claims: List[Claim], context: str) -> None:
        """
        Tier1验证 - 基于Embedding的声明-上下文匹配（零LLM调用）

        原理：计算每个声明与上下文的语义相似度
        - 相似度 >= EMBEDDING_SIMILARITY_THRESHOLD(0.55) → 支持
        - 相似度 < EMBEDDING_SUSPICIOUS_THRESHOLD(0.35) → 不支持
        - 中间值 → 待定，需Tier2验证
        """
        embedding_mgr = _get_embedding_manager()
        if embedding_mgr is None:
            logger.warning("EmbeddingManager不可用，跳过Tier1验证")
            return

        try:
            context_parts = re.split(r'[。\n]', context)
            context_parts = [p.strip() for p in context_parts if len(p.strip()) >= 10]

            if not context_parts:
                context_parts = [context[:500]]

            claim_embeddings = []
            for claim in claims:
                if claim.supported is not None:
                    continue
                emb = embedding_mgr.get_embedding(claim.text[:300])
                claim_embeddings.append((claim, emb))

            if not claim_embeddings:
                return

            context_embeddings = []
            for part in context_parts[:10]:
                emb = embedding_mgr.get_embedding(part[:300])
                context_embeddings.append(emb)

            for claim, claim_emb in claim_embeddings:
                if claim_emb is None:
                    continue

                max_sim = 0.0
                best_evidence = ""
                for i, ctx_emb in enumerate(context_embeddings):
                    if ctx_emb is None:
                        continue
                    sim = self._cosine_similarity(claim_emb, ctx_emb)
                    if sim > max_sim:
                        max_sim = sim
                        best_evidence = context_parts[i][:100] if i < len(context_parts) else ""

                claim.confidence = max_sim
                claim.verification_tier = "tier1"

                if max_sim >= self.EMBEDDING_SIMILARITY_THRESHOLD:
                    claim.supported = True
                    claim.evidence = best_evidence
                    claim.reason = f"上下文相似度={max_sim:.3f} >= {self.EMBEDDING_SIMILARITY_THRESHOLD}"
                elif max_sim < self.EMBEDDING_SUSPICIOUS_THRESHOLD:
                    claim.supported = False
                    claim.evidence = ""
                    claim.reason = f"上下文相似度={max_sim:.3f} < {self.EMBEDDING_SUSPICIOUS_THRESHOLD}，可能为幻觉"
                else:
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

        将可疑声明批量发送给LLM，要求逐条判断是否被上下文支持。
        1次LLM调用覆盖所有可疑声明，控制Token消耗。
        """
        llm = _get_llm_client()
        if llm is None:
            logger.warning("LLM不可用，跳过Tier2验证")
            return

        claims_text = "\n".join(
            f"[声明{c.index + 1}]: {c.text}" for c in claims
        )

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
            result = llm.chat(
                [{"role": "user", "content": prompt}], temperature=0.1
            )
            content = result.get("content", "") if isinstance(result, dict) else str(result)
            self._parse_tier2_result(content, claims)
        except Exception as e:
            logger.warning("Tier2 LLM验证失败: %s", str(e))

    def _parse_tier2_result(self, content: str, claims: List[Claim]) -> None:
        """解析Tier2 LLM验证结果"""
        try:
            if "{" in content and "}" in content:
                json_str = content[content.index("{"):content.rindex("}") + 1]
                parsed = json.loads(json_str)
                llm_claims = parsed.get("claims", [])

                claim_map = {c.index: c for c in claims}

                for item in llm_claims:
                    if not isinstance(item, dict):
                        continue
                    idx = item.get("index", 0)
                    if isinstance(idx, str):
                        idx = int(idx) if idx.isdigit() else 0
                    idx = idx - 1

                    if idx in claim_map:
                        claim = claim_map[idx]
                        supported = item.get("supported", None)
                        if isinstance(supported, str):
                            supported = supported.lower() in ("true", "yes", "1")
                        claim.supported = bool(supported) if supported is not None else None
                        claim.verification_tier = "tier2"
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
        """聚合声明验证结果，计算忠实度和幻觉率"""
        total = len(claims)
        supported = sum(1 for c in claims if c.supported is True)
        unsupported = sum(1 for c in claims if c.supported is False)
        uncertain = sum(1 for c in claims if c.supported is None)

        faithfulness = supported / total if total > 0 else 0.0
        hallucination_rate = unsupported / total if total > 0 else 0.0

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

        动作级别：
        - "pass": 忠实度高，无需处理
        - "flag_for_review": 幻觉率中等，标记人工审核
        - "regenerate": 幻觉率高，触发重生成
        - "block_and_alert": 幻觉率极高，阻止输出并告警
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
        """计算两个向量的余弦相似度，复用公共工具函数"""
        from app.utils.helpers import cosine_similarity
        return cosine_similarity(vec_a, vec_b)

    @staticmethod
    def _empty_result(reason: str) -> Dict[str, Any]:
        """
        返回空结果

        无上下文或空答案时，应标记为需要拦截（action=block_and_alert），
        避免LLM在无检索依据时自由发挥生成幻觉答案。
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
