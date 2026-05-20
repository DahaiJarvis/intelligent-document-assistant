"""
内容质量检测模块 - 检测检索结果中的加密残留和PDF乱码

功能：
1. 加密残留检测：识别未正确解密的base64编码内容
2. PDF CJK乱码检测：识别PyPDF2不支持CJK字体编码产生的Latin-1乱码
3. 内容异常标记：为检测结果添加质量标签，供前端展示友好提示

使用场景：
- 在检索结果返回给前端前，对sources中的content进行质量检测
- 在sources的metadata中添加content_quality字段，标记内容是否正常
"""

import re
from typing import Any, Dict, List, Optional

from app.utils.logger import logger


class ContentQualityDetector:
    """内容质量检测器 - 检测加密残留和PDF乱码"""

    # base64编码内容特征：长度>32且仅包含base64字符集（A-Z, a-z, 0-9, +, /, =）
    # 加密后的内容通常较长且无明显语义
    _BASE64_PATTERN = re.compile(r'^[A-Za-z0-9+/=]{32,}$')

    # Latin-1扩展字符范围（0x80-0xFF），CJK乱码的典型表现
    # PyPDF2处理CJK字体时，会将UTF-8字节错误解读为Latin-1字符
    _LATIN1_EXTENDED_PATTERN = re.compile(
        r'[\xc0-\xdf][\x80-\xbf]'  # 2字节UTF-8被解读为Latin-1后的模式
        r'|[\xe0-\xef][\x80-\xbf]{2}'  # 3字节UTF-8被解读为Latin-1后的模式
        r'|[\xf0-\xf7][\x80-\xbf]{3}',  # 4字节UTF-8被解读为Latin-1后的模式
        re.UNICODE,
    )

    # 常见的PDF CJK乱码字符序列
    _CJK_GARBLED_PATTERNS = [
        # 连续的Latin-1扩展字符（非正常中文文本中出现的模式）
        re.compile(r'[\xc0-\xff]{4,}'),
        # 典型的PyPDF2乱码模式：类似 "Öªºõ" "ÖªÑ§ÌÃ" 等
        re.compile(r'(?:[\xc0-\xff][\x80-\xff]){3,}'),
    ]

    # 内容质量等级
    QUALITY_NORMAL = "normal"           # 正常内容
    QUALITY_ENCRYPTED = "encrypted"     # 加密残留（未正确解密）
    QUALITY_GARBLED = "garbled"         # PDF乱码内容
    QUALITY_SUSPICIOUS = "suspicious"   # 可疑内容（无法明确判断）

    # 检测阈值
    # base64内容最小长度阈值
    _BASE64_MIN_LENGTH = 48
    # Latin-1扩展字符在内容中的最小占比阈值（超过此比例视为乱码）
    _GARBLED_RATIO_THRESHOLD = 0.15
    # 用于统计乱码的最小内容长度
    _MIN_CONTENT_LENGTH_FOR_CHECK = 20

    @classmethod
    def detect_quality(cls, content: str) -> Dict[str, Any]:
        """
        检测内容质量

        对内容进行加密残留和PDF乱码检测，返回质量评估结果。

        Args:
            content: 待检测的文本内容

        Returns:
            质量评估字典，包含：
            - quality: 质量等级（normal/encrypted/garbled/suspicious）
            - issues: 检测到的问题列表
            - confidence: 检测置信度（0.0-1.0）
        """
        if not content or len(content) < 4:
            return {
                "quality": cls.QUALITY_NORMAL,
                "issues": [],
                "confidence": 1.0,
            }

        issues = []
        quality = cls.QUALITY_NORMAL
        confidence = 0.0

        # 检测1：加密残留检测
        is_encrypted, enc_confidence = cls._check_encrypted_content(content)
        if is_encrypted:
            issues.append("content_appears_encrypted")
            quality = cls.QUALITY_ENCRYPTED
            confidence = max(confidence, enc_confidence)

        # 检测2：PDF CJK乱码检测
        is_garbled, garbled_confidence = cls._check_garbled_content(content)
        if is_garbled:
            issues.append("content_appears_garbled")
            if quality == cls.QUALITY_NORMAL:
                quality = cls.QUALITY_GARBLED
            elif quality == cls.QUALITY_ENCRYPTED:
                # 两种异常同时存在，标记为可疑
                quality = cls.QUALITY_SUSPICIOUS
            confidence = max(confidence, garbled_confidence)

        if not issues:
            confidence = 1.0

        return {
            "quality": quality,
            "issues": issues,
            "confidence": confidence,
        }

    @classmethod
    def detect_sources_quality(cls, sources: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        批量检测sources中内容质量，并添加质量标签到metadata

        对sources列表中的每个source的content进行质量检测，
        将检测结果写入metadata.content_quality字段。

        Args:
            sources: 检索结果列表

        Returns:
            添加了质量标签的检索结果列表
        """
        if not sources:
            return sources

        result = []
        for source in sources:
            item = dict(source)
            content = item.get("content", "")

            quality_info = cls.detect_quality(content)

            # 将质量信息写入metadata
            metadata = dict(item.get("metadata", {}))
            metadata["content_quality"] = quality_info
            item["metadata"] = metadata

            # 如果内容异常，添加警告标记
            if quality_info["quality"] != cls.QUALITY_NORMAL:
                logger.warning(
                    "Content quality issue detected: quality=%s, issues=%s, content_preview='%s'",
                    quality_info["quality"],
                    quality_info["issues"],
                    content[:50] if content else "",
                )

            result.append(item)

        return result

    @classmethod
    def _check_encrypted_content(cls, content: str) -> tuple:
        """
        检测是否为加密残留内容

        加密后的base64内容特征：
        1. 整段内容仅包含base64字符集（A-Z, a-z, 0-9, +, /, =）
        2. 内容较长（通常>48字符）
        3. 无明显语义和中文/英文单词

        Args:
            content: 待检测内容

        Returns:
            (is_encrypted, confidence) 元组
        """
        stripped = content.strip()

        # 去除换行后检查是否为纯base64字符串
        single_line = stripped.replace('\n', '').replace('\r', '')

        if len(single_line) < cls._BASE64_MIN_LENGTH:
            return False, 0.0

        # 检查是否完全匹配base64模式
        if cls._BASE64_PATTERN.match(single_line):
            # base64匹配成功，进一步验证不是正常内容
            # 正常的base64编码文本不会包含有意义的中文或英文单词
            has_chinese = bool(re.search(r'[\u4e00-\u9fff]', content))
            has_english_words = bool(re.search(r'\b[a-zA-Z]{4,}\b', content))

            if not has_chinese and not has_english_words:
                return True, 0.9
            elif not has_chinese:
                # 有英文单词但整体匹配base64，可能是正常编码内容
                return True, 0.5

        return False, 0.0

    @classmethod
    def _check_garbled_content(cls, content: str) -> tuple:
        """
        检测是否为PDF CJK乱码内容

        PDF CJK乱码特征：
        1. 包含大量Latin-1扩展字符（0x80-0xFF范围）
        2. 这些字符占比超过阈值
        3. 匹配典型的CJK乱码模式

        Args:
            content: 待检测内容

        Returns:
            (is_garbled, confidence) 元组
        """
        if len(content) < cls._MIN_CONTENT_LENGTH_FOR_CHECK:
            return False, 0.0

        # 统计Latin-1扩展字符数量
        extended_chars = 0
        for char in content:
            code = ord(char)
            if code >= 0x80:
                extended_chars += 1

        total_chars = len(content)
        extended_ratio = extended_chars / total_chars if total_chars > 0 else 0

        # Latin-1扩展字符占比过高
        if extended_ratio > cls._GARBLED_RATIO_THRESHOLD:
            # 进一步验证：检查典型的乱码模式
            for pattern in cls._CJK_GARBLED_PATTERNS:
                if pattern.search(content):
                    return True, min(0.7 + extended_ratio, 0.95)

            # 高比例扩展字符但无明确乱码模式，可能正常（如部分欧洲语言文本）
            if extended_ratio > 0.3:
                return True, 0.6

        return False, 0.0
