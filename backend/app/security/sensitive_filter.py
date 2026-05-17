"""
敏感信息过滤模块

本模块在日志和输出中对密码、Token、API Key等敏感信息进行脱敏处理。

脱敏规则：
1. 密码字段：替换为 ******
2. Token/JWT：保留前4位和后4位，中间用****替代
3. API Key：保留前4位，其余用****替代
4. 邮箱：保留首字母和@后域名，中间用****替代
5. 手机号：保留前3位和后4位，中间用****
6. 身份证号：保留前3位和后4位，中间用****

使用场景：
- 审计日志记录时过滤敏感字段
- API响应中隐藏敏感信息
- 调试日志中脱敏处理
"""

import re
from typing import Any, Dict, List, Optional, Pattern


class SensitiveDataFilter:
    """
    敏感信息过滤器 - 在日志和输出中脱敏处理密码、Token、API Key等

    脱敏规则：
    1. 密码字段：替换为 ****
    2. Token/JWT：保留前4位和后4位，中间用****替代
    3. API Key：保留前4位，其余用****替代
    4. 邮箱：保留首字母和@后域名，中间用****替代
    5. 手机号：保留前3位和后4位，中间用****
    6. 身份证号：保留前3位和后4位，中间用****
    """

    SENSITIVE_FIELDS = frozenset({
        "password", "password_hash", "new_password", "old_password",
        "confirm_password", "secret", "secret_key", "api_key",
        "access_token", "refresh_token", "token", "authorization",
        "credit_card", "card_number", "cvv",
    })

    FIELD_MASKS: Dict[str, str] = {
        "password": "******",
        "password_hash": "[HASH_REDACTED]",
        "new_password": "******",
        "old_password": "******",
        "confirm_password": "******",
        "secret_key": "********",
        "api_key": "****",
        "access_token": "****",
        "refresh_token": "****",
        "token": "****",
        "authorization": "****",
    }

    PATTERN_RULES: List[tuple] = [
        (
            re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
            r"\1****",
        ),
        (
            re.compile(r"(sk-|sk_live-|sk_test-)([A-Za-z0-9]{4})[A-Za-z0-9]+"),
            r"\1\2****",
        ),
        (
            re.compile(r"([A-Za-z0-9]{4})[A-Za-z0-9]{20,}([A-Za-z0-9]{4})"),
            r"\1****\2",
        ),
        (
            re.compile(r"(\d{3})\d{4}(\d{4})"),
            r"\1****\2",
        ),
        (
            re.compile(r"(\d{3})\d{11}(\d{4})"),
            r"\1***********\2",
        ),
        (
            re.compile(r"([a-zA-Z0-9])[^@]*(@[^@\s]+)"),
            r"\1****\2",
        ),
    ]

    @classmethod
    def filter_dict(cls, data: Dict[str, Any], depth: int = 0) -> Dict[str, Any]:
        """
        递归过滤字典中的敏感字段

        Args:
            data: 待过滤的字典
            depth: 递归深度，防止无限递归

        Returns:
            过滤后的字典（不修改原字典）
        """
        if depth > 10:
            return data

        filtered = {}
        for key, value in data.items():
            key_lower = key.lower()

            if key_lower in cls.SENSITIVE_FIELDS:
                filtered[key] = cls.FIELD_MASKS.get(key_lower, "****")
            elif isinstance(value, dict):
                filtered[key] = cls.filter_dict(value, depth + 1)
            elif isinstance(value, list):
                filtered[key] = cls._filter_list(value, depth + 1)
            elif isinstance(value, str):
                filtered[key] = cls.filter_text(value)
            else:
                filtered[key] = value

        return filtered

    @classmethod
    def _filter_list(cls, data: List[Any], depth: int) -> List[Any]:
        result = []
        for item in data:
            if isinstance(item, dict):
                result.append(cls.filter_dict(item, depth))
            elif isinstance(item, list):
                result.append(cls._filter_list(item, depth))
            elif isinstance(item, str):
                result.append(cls.filter_text(item))
            else:
                result.append(item)
        return result

    @classmethod
    def filter_text(cls, text: str) -> str:
        """
        使用正则模式过滤文本中的敏感信息

        按优先级依次匹配：Bearer Token → API Key → 长Token → 手机号 → 身份证 → 邮箱
        """
        result = text
        for pattern, replacement in cls.PATTERN_RULES:
            result = pattern.sub(replacement, result)
        return result

    @classmethod
    def filter_log_args(cls, args: tuple) -> tuple:
        """
        过滤日志参数中的敏感信息

        用法：logger.info("User login: %s", SensitiveDataFilter.filter_log_args((data,)))
        """
        filtered = []
        for arg in args:
            if isinstance(arg, dict):
                filtered.append(cls.filter_dict(arg))
            elif isinstance(arg, str):
                filtered.append(cls.filter_text(arg))
            elif isinstance(arg, list):
                filtered.append(cls._filter_list(arg, 0))
            else:
                filtered.append(arg)
        return tuple(filtered)


class SensitiveLogFilter:
    """
    日志过滤器 - 集成到Python logging系统，自动过滤日志中的敏感信息

    使用方式：
    import logging
    filter = SensitiveLogFilter()
    logger = logging.getLogger("app")
    logger.addFilter(filter)
    """

    SENSITIVE_PATTERNS = [
        (re.compile(r"(password[\"']?\s*[:=]\s*[\"']?)([^\"'\s,}]+)"), r"\1******"),
        (re.compile(r"(token[\"']?\s*[:=]\s*[\"']?)([A-Za-z0-9\-._~+/]{8,})", re.IGNORECASE), r"\1****"),
        (re.compile(r"(api_key[\"']?\s*[:=]\s*[\"']?)([A-Za-z0-9\-]{8,})", re.IGNORECASE), r"\1****"),
        (re.compile(r"(secret[\"']?\s*[:=]\s*[\"']?)([^\"'\s,}]+)", re.IGNORECASE), r"\1****"),
        (re.compile(r"(Authorization:\s*Bearer\s+)[A-Za-z0-9\-._~+/]+", re.IGNORECASE), r"\1****"),
    ]

    def filter(self, record: "logging.LogRecord") -> bool:
        for pattern, replacement in self.SENSITIVE_PATTERNS:
            record.msg = pattern.sub(replacement, str(record.msg))
        return True
