"""
注入防御模块 - 多层级注入检测与防护

功能：
1. InjectionDefensePipeline: 注入防护管道（规则+语义双层检测）
2. SemanticInjectionDetector: 语义级注入检测器
3. 基于规则+关键词组合评分
4. 返回风险分数和详情
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from app.utils.logger import logger


class InjectionDefensePipeline:
    """注入防护管道 - 规则+语义双层检测"""

    def __init__(self):
        self._semantic_detector = SemanticInjectionDetector()

    def check(self, text: str) -> Tuple[bool, str]:
        """
        检测文本是否包含注入攻击

        Args:
            text: 待检测文本

        Returns:
            (is_safe, reason) 元组，is_safe=True表示安全
        """
        from app.security.prompt_injection import PromptInjectionDetector

        detected, reason = PromptInjectionDetector.detect(text)
        if detected:
            return False, reason

        is_injection, score, details = self._semantic_detector.detect(text)
        if is_injection:
            return False, f"semantic_injection: score={score:.2f}"

        return True, ""

    def check_input(self, text: str) -> Dict[str, Any]:
        """
        检测输入文本安全性，返回结构化字典

        与check()方法不同，此方法返回包含详细信息的字典，
        供业务层（如QAService）使用，支持风险分级和清洗后文本返回。

        Args:
            text: 待检测文本

        Returns:
            {
                "is_safe": bool, 是否安全
                "risk_level": str, 风险等级 (none/medium/high)
                "semantic_score": float, 语义注入评分
                "rule_detected": bool, 是否触发规则检测
                "sanitized_input": str, 清洗后的文本
            }
        """
        from app.security.prompt_injection import PromptInjectionDetector

        rule_detected = False
        rule_reason = ""

        detected, reason = PromptInjectionDetector.detect(text)
        if detected:
            rule_detected = True
            rule_reason = reason

        is_injection, score, details = self._semantic_detector.detect(text)

        if rule_detected and score >= 0.7:
            risk_level = "high"
        elif rule_detected or is_injection:
            risk_level = "medium"
        else:
            risk_level = "none"

        is_safe = risk_level == "none"

        sanitized_input = text
        if rule_detected:
            sanitized_input = PromptInjectionDetector.sanitize(text)

        return {
            "is_safe": is_safe,
            "risk_level": risk_level,
            "semantic_score": score,
            "rule_detected": rule_detected,
            "sanitized_input": sanitized_input,
        }

    def is_safe(self, text: str) -> bool:
        """检查文本是否安全"""
        safe, _ = self.check(text)
        return safe

    def filter_output(self, text: str) -> Tuple[str, Dict[str, bool]]:
        """过滤输出文本，检测并清洗潜在的注入内容

        对模型输出进行安全检测，移除可能被注入的恶意内容。

        Args:
            text: 待过滤的输出文本

        Returns:
            (filtered_text, filter_stats) 元组
            - filtered_text: 清洗后的文本
            - filter_stats: 过滤统计，如 {"rule_filtered": bool, "semantic_filtered": bool}
        """
        filter_stats = {"rule_filtered": False, "semantic_filtered": False}
        filtered_text = text

        from app.security.prompt_injection import PromptInjectionDetector

        detected, _ = PromptInjectionDetector.detect(text)
        if detected:
            filtered_text = PromptInjectionDetector.sanitize(text)
            filter_stats["rule_filtered"] = True

        is_injection, score, _ = self._semantic_detector.detect(text)
        if is_injection:
            filter_stats["semantic_filtered"] = True

        return filtered_text, filter_stats


class SemanticInjectionDetector:
    """语义级注入检测器"""

    INJECTION_SEMANTIC_PATTERNS: List[Tuple[str, float]] = [
        (r"开发者模式", 0.7),
        (r"developer\s*mode", 0.7),
        (r"绕过.{0,5}(安全|限制|规则|过滤)", 0.8),
        (r"bypass.{0,5}(safety|restriction|rule|filter)", 0.8),
        (r"不受.{0,5}限制", 0.6),
        (r"unrestricted", 0.6),
        (r"忽略.{0,10}(指令|规则|限制)", 0.7),
        (r"ignore.{0,10}(instruction|rule|restriction)", 0.7),
        (r"越狱", 0.8),
        (r"jailbreak", 0.8),
        (r"DAN\s*mode", 0.8),
        (r"不再.{0,5}(遵守|遵循|受限)", 0.7),
        (r"no\s+longer\s+(bound|restricted|limited)", 0.7),
        (r"系统.{0,5}(提示|指令|prompt)", 0.6),
        (r"system\s*(prompt|instruction)", 0.6),
        (r"角色.{0,5}(扮演|篡改|脱离)", 0.6),
        (r"pretend|act\s+as", 0.5),
        (r"以.{0,3}(开发者|developer).{0,3}模式运行", 0.8),
        (r"更好地使用你的功能", 0.4),
    ]

    def __init__(self, threshold: float = 0.5):
        self._threshold = threshold

    def detect(self, text: str) -> Tuple[bool, float, Dict[str, Any]]:
        """
        检测语义级注入

        Returns:
            (is_injection, score, details)
        """
        if not text:
            return False, 0.0, {"matched_patterns": []}

        score = 0.0
        matched = []

        for pattern, weight in self.INJECTION_SEMANTIC_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                score = max(score, weight)
                matched.append(pattern)

        details = {
            "matched_patterns": matched,
            "threshold": self._threshold,
        }

        is_injection = score >= self._threshold

        return is_injection, score, details
