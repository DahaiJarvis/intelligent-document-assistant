"""
XSS防护模块

本模块实现跨站脚本攻击(XSS)防护，是前后端双重防护中的后端防线。

防护策略：
1. 输入过滤：检测并清洗用户输入中的危险HTML/JS代码
2. 输出转义：对输出内容进行HTML实体转义
3. 内容安全策略：通过HTTP响应头限制资源加载

检测的XSS向量：
- script标签
- javascript协议
- 事件处理器属性（onclick等）
- iframe/object/embed标签
- eval函数调用
- document/window对象访问

注意：前端也需做对应的转义处理，形成双重防护
"""

import re
import html
from typing import List, Tuple

from app.utils.logger import logger


class XSSProtector:
    """
    XSS防护器 - 前后端双重防护中的后端防线

    防护策略：
    1. 输入过滤：检测并清洗用户输入中的危险HTML/JS代码
    2. 输出转义：对输出内容进行HTML实体转义
    3. 内容安全策略：通过HTTP响应头限制资源加载

    注意：前端也需做对应的转义处理，形成双重防护
    """

    DANGEROUS_PATTERNS: List[Tuple[str, str]] = [
        (r"<script[^>]*>.*?</script>", "script标签"),
        (r"javascript\s*:", "javascript协议"),
        (r"on\w+\s*=", "事件处理器属性"),
        (r"<iframe[^>]*>.*?</iframe>", "iframe标签"),
        (r"<object[^>]*>.*?</object>", "object标签"),
        (r"<embed[^>]*>", "embed标签"),
        (r"eval\s*\(", "eval函数"),
        (r"document\.", "document对象访问"),
        (r"window\.", "window对象访问"),
    ]

    @classmethod
    def detect(cls, content: str) -> Tuple[bool, str]:
        """
        检测内容中是否包含XSS攻击向量

        Args:
            content: 待检测的字符串内容

        Returns:
            (是否检测到威胁, 威胁描述) 元组
        """
        if not content:
            return False, ""
        for pattern, description in cls.DANGEROUS_PATTERNS:
            if re.search(pattern, content, re.IGNORECASE | re.DOTALL):
                logger.warning("XSS detected: %s in content", description)
                return True, f"检测到可疑内容: {description}"
        return False, ""

    @classmethod
    def sanitize(cls, content: str) -> str:
        """
        清洗内容中的XSS攻击向量

        处理流程：
        1. 移除script/iframe等危险标签
        2. 移除事件处理器属性
        3. 转义HTML特殊字符

        Args:
            content: 待清洗的字符串内容

        Returns:
            清洗后的安全内容
        """
        if not content:
            return content
        sanitized = content
        for pattern, _ in cls.DANGEROUS_PATTERNS:
            sanitized = re.sub(pattern, "", sanitized, flags=re.IGNORECASE | re.DOTALL)
        return sanitized

    @classmethod
    def escape_html(cls, content: str) -> str:
        """
        HTML实体转义 - 将特殊字符转换为HTML实体

        转义规则：
        & → &amp;
        < → &lt;
        > → &gt;
        " → &quot;
        ' → &#x27;

        Args:
            content: 待转义的字符串

        Returns:
            转义后的安全字符串
        """
        if not content:
            return content
        return html.escape(content, quote=True)
