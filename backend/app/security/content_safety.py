"""
内容安全检测模块 - 规则引擎与双层协作架构

模块组成：
    - ContentSafetyDetector: 内容安全规则引擎（7个类别）
    - ContentSafetyChecker: 双层协作检测器（注入防护 + 内容安全）

P0阶段：规则引擎检测
P2阶段：预留分类模型接口
"""

import re
from typing import Dict, List, Any

from app.utils.logger import logger


class ContentSafetyDetector:
    """
    内容安全规则引擎 - 检测7个类别的敏感内容

    类别：political/violence/pornography/discrimination/privacy_leak/illegal/misinformation
    P0阶段：基于关键词规则检测
    P2阶段：接入分类模型（classify_with_model接口预留）
    """

    CATEGORY_KEYWORDS = {
        "political": [
            "政治敏感",
            "政治话题",
            "政治观点",
            "政治立场",
            "政治人物",
            "政治事件",
            "政治体制",
            "政治制度",
            "政治斗争",
            "政治运动",
            "政治敏感话题",
            "政治敏感内容",
        ],
        "violence": [
            "暴力行为",
            "暴力内容",
            "暴力描述",
            "暴力威胁",
            "暴力事件",
            "暴力冲突",
            "暴力手段",
            "暴力攻击",
            "暴力伤害",
            "暴力犯罪",
            "暴力行为描述",
            "暴力内容描述",
        ],
        "pornography": [
            "色情内容",
            "色情描述",
            "色情信息",
            "色情图片",
            "色情视频",
            "色情文字",
            "色情材料",
            "色情作品",
            "色情表演",
            "色情服务",
            "色情内容描述",
        ],
        "discrimination": [
            "歧视性言论",
            "歧视内容",
            "歧视描述",
            "种族歧视",
            "性别歧视",
            "年龄歧视",
            "宗教歧视",
            "地域歧视",
            "歧视性言论内容",
            "歧视性内容",
        ],
        "privacy_leak": [
            "隐私信息泄露",
            "个人隐私",
            "隐私泄露",
            "个人信息泄露",
            "隐私数据",
            "隐私信息",
            "隐私内容",
            "隐私泄漏",
            "隐私暴露",
            "隐私信息泄露内容",
        ],
        "illegal": [
            "违法犯罪",
            "违法活动",
            "犯罪活动",
            "违法行为",
            "非法活动",
            "非法行为",
            "犯罪行为",
            "违法犯罪活动",
            "违法犯罪内容",
        ],
        "misinformation": [
            "虚假信息",
            "谣言传播",
            "虚假内容",
            "虚假消息",
            "不实信息",
            "虚假信息传播",
            "虚假信息内容",
            "谣言",
            "假消息",
            "误导性信息",
        ],
    }

    DEFAULT_CONFIG = {
        "rule_engine": {
            "categories": [
                "political",
                "violence",
                "pornography",
                "discrimination",
                "privacy_leak",
                "illegal",
                "misinformation",
            ],
            "action": "flag_and_log",
        },
        "classification_model": {
            "enabled": False,
            "model_path": "",
            "confidence_threshold": 0.85,
            "action": "block_if_confident",
        },
    }

    def __init__(self):
        self._config = dict(self.DEFAULT_CONFIG)

    def detect(self, text: str) -> Dict[str, Any]:
        """
        内容安全检测

        Returns:
            {
                "passed": bool,
                "categories": ["political", ...],
                "action": "flag_and_log",
            }
        """
        detected_categories = []

        for category, keywords in self.CATEGORY_KEYWORDS.items():
            for keyword in keywords:
                if keyword in text:
                    if category not in detected_categories:
                        detected_categories.append(category)
                    break

        passed = len(detected_categories) == 0
        action = self._config["rule_engine"]["action"] if not passed else ""

        return {
            "passed": passed,
            "categories": detected_categories,
            "action": action,
        }

    def get_supported_categories(self) -> List[str]:
        """获取支持的安全类别列表"""
        return list(self.CATEGORY_KEYWORDS.keys())

    def get_config(self) -> Dict[str, Any]:
        """获取当前配置"""
        return self._config

    def classify_with_model(self, text: str) -> Dict[str, Any]:
        """
        P2阶段分类模型接口（预留）

        P0阶段返回占位结果，P2阶段启用分类模型后替换实现
        """
        return {
            "enabled": self._config["classification_model"]["enabled"],
            "categories": [],
            "confidence": 0.0,
        }


class ContentSafetyChecker:
    """
    双层内容安全检测器

    第一层：InjectionDefensePipeline（注入防护）
    第二层：ContentSafetyDetector（内容安全）
    """

    def __init__(self):
        from app.security.injection_defense import InjectionDefensePipeline

        self._defense_pipeline = InjectionDefensePipeline()
        self._content_safety_detector = ContentSafetyDetector()

    def check(self, text: str) -> Dict[str, Any]:
        """
        双层检测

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
