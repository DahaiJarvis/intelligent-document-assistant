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

    def is_safe(self, text: str) -> bool:
        """检查文本是否安全"""
        safe, _ = self.check(text)
        return safe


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
