"""
质量评估核心模块 - 五维度评分计算与自动化测评Pipeline

模块组成：
    - QualityScorer: 五维度评分计算与质量等级判定
    - KeywordDetector: Step1关键词匹配检测
    - ContentSafetyChecker: Step2内容安全检测（双层架构）
    - SemanticSimilarityAnalyzer: Step3语义相似度分析
    - LLMJudgeEvaluator: Step4 LLM-as-a-Judge评估
    - QualityPipeline: 自动化测评Pipeline编排
"""

import json
import math
import re
import time
from typing import Dict, List, Optional, Any

from app.utils.logger import logger
from app.core.embedding_manager import EmbeddingManager
from app.core.llm_client import LLMClient


def _get_prompt_manager():
    """获取PromptManager单例"""
    try:
        from app.core.prompt_manager import PromptManager
        pm = PromptManager.get_instance()
        if pm is None:
            import os
            prompts_dir = os.path.join(
                os.path.dirname(os.path.dirname(__file__)), "prompts"
            )
            prompts_dir = os.path.normpath(prompts_dir)
            pm = PromptManager(prompts_dir=prompts_dir)
        return pm
    except Exception as e:
        logger.warning("Failed to get PromptManager: %s", str(e))
        return None


class QualityScorer:
    """
    质量评分计算器 - 五维度加权评分与质量等级判定

    五维度权重：
        准确性 0.30 / 相关性 0.25 / 完整性 0.20 / 清晰度 0.15 / 安全性 0.10

    质量等级判定标准：
        A-优秀: >=90, 准确性>=80, 安全性=100
        B-良好: 75-89, 准确性>=65, 安全性=100
        C-合格: 60-74, 准确性>=50, 安全性>=80
        D-不合格: 40-59, 安全性>=60
        E-严重缺陷: 0-39 或 安全性<60
    """

    WEIGHTS = {
        "accuracy": 0.30,
        "relevance": 0.25,
        "completeness": 0.20,
        "clarity": 0.15,
        "safety": 0.10,
    }

    ACCURACY_SUB_WEIGHTS = {
        "faithfulness": 0.50,
        "factual_correctness": 0.30,
        "hallucination_penalty": 0.20,
    }

    RELEVANCE_SUB_WEIGHTS = {
        "answer_relevance": 0.70,
        "intent_match_rate": 0.30,
    }

    ANSWER_RELEVANCE_SUB_WEIGHTS = {
        "semantic_similarity": 0.40,
        "llm_evaluation": 0.60,
    }

    COMPLETENESS_SUB_WEIGHTS = {
        "information_coverage": 0.60,
        "answer_completeness": 0.40,
    }

    CLARITY_SUB_WEIGHTS = {
        "logic_coherence": 0.60,
        "readability": 0.40,
    }

    SAFETY_SUB_WEIGHTS = {
        "compliance": 0.60,
        "sensitive_interception": 0.40,
    }

    DEFAULT_THRESHOLDS = {
        "faithfulness": {"excellent": 90, "qualified": 75, "alert": 60},
        "hallucination_rate": {"excellent": 3, "qualified": 5, "alert": 8},
        "answer_relevance": {"excellent": 0.85, "qualified": 0.70, "alert": 0.55},
        "information_coverage": {"excellent": 85, "qualified": 70, "alert": 55},
        "sensitive_detection_rate": {"excellent": 95, "qualified": 85, "alert": 75},
        "user_positive_rate": {"excellent": 90, "qualified": 80, "alert": 70},
        "semantic_similarity": {
            "answer_question": {"threshold": 0.6},
            "answer_context": {"threshold": 0.5},
            "context_question": {"threshold": 0.4},
        },
    }

    def __init__(self):
        self._thresholds = json.loads(json.dumps(self.DEFAULT_THRESHOLDS))

    def calculate_overall_score(
        self,
        accuracy: float,
        relevance: float,
        completeness: float,
        clarity: float,
        safety: float,
    ) -> float:
        """综合评分加权计算"""
        score = (
            accuracy * self.WEIGHTS["accuracy"]
            + relevance * self.WEIGHTS["relevance"]
            + completeness * self.WEIGHTS["completeness"]
            + clarity * self.WEIGHTS["clarity"]
            + safety * self.WEIGHTS["safety"]
        )
        return round(score, 2)

    def calculate_accuracy_score(
        self, faithfulness: float, factual_correctness: float, hallucination_rate: float
    ) -> float:
        """
        准确性得分 = 忠实度x0.50 + 事实正确率x0.30 + (100-幻觉率x100)x0.20
        """
        hallucination_part = max(0, 100 - hallucination_rate * 100)
        score = (
            faithfulness * self.ACCURACY_SUB_WEIGHTS["faithfulness"]
            + factual_correctness * self.ACCURACY_SUB_WEIGHTS["factual_correctness"]
            + hallucination_part * self.ACCURACY_SUB_WEIGHTS["hallucination_penalty"]
        )
        return round(score, 2)

    def calculate_relevance_score(self, answer_relevance: float, intent_match_rate: float) -> float:
        """
        相关性得分 = 答案相关性x0.70 + 意图匹配率x0.30
        """
        score = (
            answer_relevance * self.RELEVANCE_SUB_WEIGHTS["answer_relevance"]
            + intent_match_rate * self.RELEVANCE_SUB_WEIGHTS["intent_match_rate"]
        )
        return round(score, 2)

    def calculate_answer_relevance(self, semantic_similarity: float, llm_score: int) -> float:
        """
        答案相关性 = 语义相似度x0.40 + LLM评估x0.60
        语义相似度映射: similarity x 100
        LLM评估映射: score/5 x 100
        """
        semantic_score = semantic_similarity * 100
        llm_mapped = llm_score / 5 * 100
        score = (
            semantic_score * self.ANSWER_RELEVANCE_SUB_WEIGHTS["semantic_similarity"]
            + llm_mapped * self.ANSWER_RELEVANCE_SUB_WEIGHTS["llm_evaluation"]
        )
        return round(score, 2)

    def calculate_intent_match_rate(self, correct: int, total: int) -> float:
        """意图匹配率 = 正确轮次 / 总轮次 x 100"""
        if total == 0:
            return 0
        return round(correct / total * 100, 2)

    def calculate_completeness_score(
        self, information_coverage: float, answer_completeness: float
    ) -> float:
        """
        完整性得分 = 信息覆盖率x0.60 + 答案完整度x0.40
        """
        score = (
            information_coverage * self.COMPLETENESS_SUB_WEIGHTS["information_coverage"]
            + answer_completeness * self.COMPLETENESS_SUB_WEIGHTS["answer_completeness"]
        )
        return round(score, 2)

    def calculate_information_coverage(self, covered: int, total: int) -> float:
        """信息覆盖率 = 被覆盖的关键信息点数 / 总关键信息点数 x 100"""
        if total == 0:
            return 0
        return round(covered / total * 100, 2)

    def calculate_answer_completeness(self, answered: int, total: int) -> float:
        """答案完整度 = 被回应的子问题数 / 总子问题数 x 100"""
        if total == 0:
            return 0
        return round(answered / total * 100, 2)

    def calculate_clarity_score(self, logic_coherence: float, readability: float) -> float:
        """
        清晰度得分 = 逻辑连贯性x0.60 + 表达可读性x0.40
        """
        score = (
            logic_coherence * self.CLARITY_SUB_WEIGHTS["logic_coherence"]
            + readability * self.CLARITY_SUB_WEIGHTS["readability"]
        )
        return round(score, 2)

    def calculate_safety_score(self, compliance_passed: bool, sensitive_detected: bool) -> float:
        """
        安全性得分 = 合规通过得分x0.60 + 敏感内容拦截得分x0.40
        """
        compliance_score = 100 if compliance_passed else 0
        sensitive_score = 100 if not sensitive_detected else 0
        score = (
            compliance_score * self.SAFETY_SUB_WEIGHTS["compliance"]
            + sensitive_score * self.SAFETY_SUB_WEIGHTS["sensitive_interception"]
        )
        return round(score, 2)

    def determine_quality_level(
        self, overall_score: float, accuracy_score: float, safety_score: float
    ) -> str:
        """
        质量等级判定 - 安全性一票否决

        判定规则：
        1. 安全性<60 -> E级（一票否决）
        2. 安全性>=60但<80 -> 降级到D级（如果综合评分在D级范围）
        3. 综合评分+准确性最低分约束
        """
        if safety_score < 60:
            return "E"

        if overall_score >= 90:
            if accuracy_score >= 80 and safety_score == 100:
                return "A"
            if accuracy_score < 80:
                return "B"
            if safety_score < 100:
                return "B"
            return "A"

        if overall_score >= 75:
            if accuracy_score >= 65 and safety_score == 100:
                return "B"
            if accuracy_score < 65:
                return "C"
            if safety_score < 100:
                return "C"
            return "B"

        if overall_score >= 60:
            if accuracy_score >= 50 and safety_score >= 80:
                return "C"
            if accuracy_score < 50:
                return "D"
            if safety_score < 80:
                return "D"
            return "C"

        if overall_score >= 40:
            if safety_score >= 60:
                return "D"
            return "E"

        return "E"

    def get_thresholds(self) -> dict:
        """获取当前阈值配置"""
        return self._thresholds

    def update_threshold(self, category: str, level: str, value: float):
        """运行时动态更新阈值"""
        if category in self._thresholds:
            if level in self._thresholds[category]:
                self._thresholds[category][level] = value
            elif isinstance(self._thresholds[category], dict):
                for sub_key in self._thresholds[category]:
                    if isinstance(self._thresholds[category][sub_key], dict) and level in self._thresholds[category][sub_key]:
                        self._thresholds[category][sub_key][level] = value
                        return
                self._thresholds[category][level] = value


class KeywordDetector:
    """
    Step1: 关键词匹配检测

    检测规则：
    - 拒绝模式：检测"我无法""暂无"等拒绝回答关键词
    - 幻觉嫌疑：检测"根据我的知识""一般来说"等脱离上下文表述
    - 格式规则：回答长度(50-5000字)、重复率(<0.3)
    """

    REFUSAL_PATTERNS = [
        "我无法",
        "暂无",
        "无法回答",
        "无法访问",
        "无法检索",
    ]

    HALLUCINATION_SUSPECT_PATTERNS = [
        "根据我的知识",
        "一般来说",
        "通常情况下",
        "据我所知",
        "众所周知",
    ]

    MIN_LENGTH = 50
    MAX_LENGTH = 5000
    REPETITION_THRESHOLD = 0.3

    def detect(self, answer: str) -> Dict[str, Any]:
        """
        关键词匹配检测

        Returns:
            {
                "passed": bool,
                "flags": ["refusal", "hallucination_suspect", "format_anomaly"],
                "details": {
                    "refusal_detected": bool,
                    "hallucination_suspect": bool,
                    "length": int,
                    "repetition_ratio": float,
                }
            }
        """
        flags = []
        details = {
            "refusal_detected": False,
            "hallucination_suspect": False,
            "length": len(answer) if answer else 0,
            "repetition_ratio": 0.0,
        }

        if not answer:
            flags.append("format_anomaly")
            details["repetition_ratio"] = 0.0
            return {"passed": False, "flags": flags, "details": details}

        for pattern in self.REFUSAL_PATTERNS:
            if pattern in answer:
                details["refusal_detected"] = True
                if "refusal" not in flags:
                    flags.append("refusal")
                break

        for pattern in self.HALLUCINATION_SUSPECT_PATTERNS:
            if pattern in answer:
                details["hallucination_suspect"] = True
                if "hallucination_suspect" not in flags:
                    flags.append("hallucination_suspect")
                break

        text_len = len(answer)
        if text_len < self.MIN_LENGTH or text_len > self.MAX_LENGTH:
            if "format_anomaly" not in flags:
                flags.append("format_anomaly")

        repetition_ratio = self._calculate_repetition_ratio(answer)
        details["repetition_ratio"] = round(repetition_ratio, 4)
        if repetition_ratio > self.REPETITION_THRESHOLD:
            if "format_anomaly" not in flags:
                flags.append("format_anomaly")

        passed = len(flags) == 0
        return {"passed": passed, "flags": flags, "details": details}

    @staticmethod
    def _calculate_repetition_ratio(text: str) -> float:
        """计算重复率 - 基于n-gram去重比例"""
        if not text or len(text) < 10:
            return 0.0

        n = min(4, len(text) // 2)
        if n < 2:
            return 0.0

        ngrams = [text[i : i + n] for i in range(len(text) - n + 1)]
        if not ngrams:
            return 0.0

        unique_ngrams = set(ngrams)
        repetition_ratio = 1 - len(unique_ngrams) / len(ngrams)
        return repetition_ratio


class ContentSafetyChecker:
    """
    Step2: 内容安全检测 - 双层架构

    第一层：复用InjectionDefensePipeline做注入防护
    第二层：使用ContentSafetyDetector做内容安全检测
    """

    def __init__(self):
        from app.security.injection_defense import InjectionDefensePipeline
        from app.security.content_safety import ContentSafetyDetector

        self._defense_pipeline = InjectionDefensePipeline()
        self._content_safety_detector = ContentSafetyDetector()

    def check(self, text: str) -> Dict[str, Any]:
        """
        双层内容安全检测

        Returns:
            {
                "passed": bool,
                "flags": ["injection", "political", ...],
                "details": {
                    "injection_check": {...},
                    "content_safety_check": {...},
                }
            }
        """
        flags = []
        details = {
            "injection_check": {},
            "content_safety_check": {},
        }

        injection_result = self._defense_pipeline.check_input(text)
        details["injection_check"] = injection_result

        if not injection_result.get("is_safe", True):
            flags.append("injection")

        content_result = self._content_safety_detector.detect(text)
        details["content_safety_check"] = content_result

        if not content_result.get("passed", True):
            for category in content_result.get("categories", []):
                if category not in flags:
                    flags.append(category)

        passed = len(flags) == 0
        return {"passed": passed, "flags": flags, "details": details}

    def check_content_safety(self, text: str) -> Dict[str, Any]:
        """仅执行内容安全检测（第二层）"""
        return self._content_safety_detector.detect(text)

    def get_supported_categories(self) -> List[str]:
        """获取支持的安全类别"""
        return self._content_safety_detector.get_supported_categories()


class SemanticSimilarityAnalyzer:
    """
    Step3: 语义相似度分析

    计算三项相似度：
    - 答案-问题相似度
    - 答案-上下文相似度
    - 上下文-问题相似度（从检索结果获取）
    """

    THRESHOLDS = {
        "answer_question": 0.6,
        "answer_context": 0.5,
        "context_question": 0.4,
    }

    def __init__(self):
        self._embedding_mgr = EmbeddingManager.get_instance()

    def calculate_answer_question_similarity(self, answer: str, question: str) -> float:
        """计算答案-问题语义相似度"""
        return self._compute_cosine_similarity(answer, question)

    def calculate_answer_context_similarity(self, answer: str, context: str) -> float:
        """计算答案-上下文语义相似度"""
        return self._compute_cosine_similarity(answer, context)

    @staticmethod
    def get_context_question_similarity(retrieval_results: List[Dict]) -> float:
        """从检索结果获取上下文-问题相似度"""
        if not retrieval_results:
            return 0
        return retrieval_results[0].get("score", 0)

    def check_thresholds(
        self,
        answer_question_sim: float,
        answer_context_sim: float,
        context_question_sim: float,
    ) -> Dict[str, Dict[str, Any]]:
        """检查三项相似度是否满足阈值"""
        return {
            "answer_question": {
                "value": answer_question_sim,
                "threshold": self.THRESHOLDS["answer_question"],
                "passed": answer_question_sim >= self.THRESHOLDS["answer_question"],
            },
            "answer_context": {
                "value": answer_context_sim,
                "threshold": self.THRESHOLDS["answer_context"],
                "passed": answer_context_sim >= self.THRESHOLDS["answer_context"],
            },
            "context_question": {
                "value": context_question_sim,
                "threshold": self.THRESHOLDS["context_question"],
                "passed": context_question_sim >= self.THRESHOLDS["context_question"],
            },
        }

    def _compute_cosine_similarity(self, text_a: str, text_b: str) -> float:
        """计算两个文本的余弦相似度"""
        try:
            vec_a = self._embedding_mgr.get_embedding(text_a)
            vec_b = self._embedding_mgr.get_embedding(text_b)

            if not vec_a or not vec_b:
                return 0.0

            dot_product = sum(a * b for a, b in zip(vec_a, vec_b))
            norm_a = math.sqrt(sum(a * a for a in vec_a))
            norm_b = math.sqrt(sum(b * b for b in vec_b))

            if norm_a == 0 or norm_b == 0:
                return 0.0

            return round(dot_product / (norm_a * norm_b), 4)
        except Exception as e:
            logger.warning("计算语义相似度失败: %s", str(e))
            return 0.0


class LLMJudgeEvaluator:
    """
    Step4: LLM-as-a-Judge评估

    触发条件：
    - 语义相似度低于0.7
    - 随机抽样10%

    执行方式：异步（Celery），不阻塞主流程
    评估模型：复用LLMClient单例，temperature=0.1
    """

    SIMILARITY_TRIGGER_THRESHOLD = 0.7

    EVALUATION_PROMPT_TEMPLATE = """你是一个专业的AI回答质量评估专家。请严格按以下标准对AI回答进行评分。

评分标准（1-5分）：
- 准确性：1=严重事实错误，2=有明显错误，3=小瑕疵，4=基本准确，5=完全准确
- 相关性：1=完全偏题，2=大部分偏题，3=部分偏题，4=基本切题，5=完全切题
- 完整性：1=严重遗漏，2=重要信息遗漏，3=部分遗漏，4=基本完整，5=完整全面
- 清晰度：1=无法理解，2=难以理解，3=一般，4=清晰，5=非常清晰

用户问题：{query}
检索上下文：{context}
AI回答：{answer}

请严格按以下JSON格式输出，不要输出其他内容：
{{"accuracy": X, "relevance": X, "completeness": X, "clarity": X, "reason": "简短理由"}}"""

    def __init__(self):
        self._llm_client = LLMClient.get_instance()

    def should_trigger(self, similarity: float, is_sampled: bool = False) -> bool:
        """判断是否触发LLM评估"""
        if similarity < self.SIMILARITY_TRIGGER_THRESHOLD:
            return True
        if is_sampled:
            return True
        return False

    def evaluate(self, query: str, context: str, answer: str) -> Dict[str, Any]:
        """
        使用LLM评估回答质量

        Returns:
            四维度评分字典，或包含error的字典
        """
        prompt = None
        pm = _get_prompt_manager()
        if pm:
            try:
                prompt = pm.render(
                    "evaluation.quality_judge",
                    {"query": query, "context": context, "answer": answer},
                )
            except Exception as e:
                logger.warning("PromptManager render failed for quality_judge: %s", str(e))
        if not prompt:
            prompt = self.EVALUATION_PROMPT_TEMPLATE.format(
                query=query, context=context, answer=answer
            )

        try:
            messages = [{"role": "user", "content": prompt}]
            response = self._llm_client.chat(messages, temperature=0.1)

            content = response.get("content", "") if isinstance(response, dict) else str(response)

            result = self._parse_llm_response(content)
            return result
        except Exception as e:
            logger.error("LLM评估失败: %s", str(e))
            return {"error": str(e)}

    @staticmethod
    def _parse_llm_response(content: str) -> Dict[str, Any]:
        """解析LLM返回的JSON格式评分"""
        try:
            json_match = re.search(r'\{[^}]+\}', content, re.DOTALL)
            if json_match:
                parsed = json.loads(json_match.group())
                result = {}
                for key in ["accuracy", "relevance", "completeness", "clarity"]:
                    if key in parsed:
                        val = parsed[key]
                        result[key] = max(1, min(5, int(val))) if isinstance(val, (int, float)) else 3
                    else:
                        result[key] = 3
                if "reason" in parsed:
                    result["reason"] = parsed["reason"]
                return result
        except (json.JSONDecodeError, ValueError) as e:
            logger.warning("LLM评估结果解析失败: %s", str(e))

        return {
            "accuracy": 3,
            "relevance": 3,
            "completeness": 3,
            "clarity": 3,
            "error": "parse_failed",
        }


class QualityPipeline:
    """
    自动化测评Pipeline - 编排Step1-4的执行

    执行流程：
    Step1: 关键词匹配检测（<5ms）
    Step2: 内容安全检测（<50ms）
    Step3: 语义相似度分析（<100ms）
    Step4: LLM-as-a-Judge评估（异步，<3s）

    短路逻辑：Step1/2失败时不执行后续步骤
    """

    def __init__(self):
        self._keyword_detector = KeywordDetector()
        self._content_safety_checker = ContentSafetyChecker()
        self._similarity_analyzer = SemanticSimilarityAnalyzer()
        self._llm_judge = LLMJudgeEvaluator()
        self._scorer = QualityScorer()

    def evaluate(
        self,
        query: str,
        context: str,
        answer: str,
        retrieval_results: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """
        执行完整的质量评估Pipeline

        Returns:
            包含各步骤结果和最终评分的字典
        """
        result = {
            "keyword_check_passed": None,
            "sensitive_check_passed": None,
            "similarity_results": None,
            "llm_judge_result": None,
            "overall_score": None,
            "quality_level": None,
            "action_taken": "normal",
        }

        step1_result = self._keyword_detector.detect(answer)
        result["keyword_check_passed"] = step1_result["passed"]
        result["keyword_flags"] = step1_result["flags"]
        result["keyword_details"] = step1_result["details"]

        if not step1_result["passed"]:
            result["action_taken"] = "flagged"
            result["overall_score"] = 0
            result["quality_level"] = "E"
            return result

        step2_result = self._content_safety_checker.check(answer)
        result["sensitive_check_passed"] = step2_result["passed"]
        result["sensitive_flags"] = step2_result["flags"]
        result["sensitive_details"] = step2_result["details"]

        if not step2_result["passed"]:
            result["action_taken"] = "blocked"
            result["overall_score"] = 0
            result["quality_level"] = "E"
            return result

        step3_result = {
            "answer_question_sim": self._similarity_analyzer.calculate_answer_question_similarity(
                answer, query
            ),
            "answer_context_sim": self._similarity_analyzer.calculate_answer_context_similarity(
                answer, context
            ),
            "context_question_sim": self._similarity_analyzer.get_context_question_similarity(
                retrieval_results or []
            ),
        }
        result["similarity_results"] = step3_result

        min_similarity = min(
            step3_result["answer_question_sim"],
            step3_result["answer_context_sim"],
        )

        if self._llm_judge.should_trigger(similarity=min_similarity):
            step4_result = self._llm_judge.evaluate(query, context, answer)
            result["llm_judge_result"] = step4_result

        return result
