"""
文档脱敏引擎

实现文档内容级别的PII脱敏处理，支持：
1. 掩码脱敏：用*替换部分字符，保留部分信息可辨识
2. 替换脱敏：用虚拟值替换真实值
3. 删除脱敏：直接移除敏感信息
4. 泛化脱敏：将精确值泛化为范围值

技术指标：
- 脱敏准确率>99%
- 支持按PII类型和场景配置脱敏策略
"""

import re
import uuid
from typing import Any, Dict, List, Optional

from app.core.pii_detector import PIIDetector
from app.utils.logger import logger


class DataMasker:
    """
    文档脱敏引擎

    脱敏策略：
    1. mask(掩码)：保留部分字符，其余用*替代
    2. replace(替换)：用虚拟值替换真实值
    3. delete(删除)：直接移除敏感信息
    4. generalize(泛化)：将精确值泛化为范围值

    每种PII类型可配置不同的脱敏策略，支持按场景覆盖默认策略。
    """

    DEFAULT_STRATEGIES = {
        "id_card": {"strategy": "mask", "mask_char": "*", "keep_start": 3, "keep_end": 4},
        "bank_card": {"strategy": "mask", "mask_char": "*", "keep_start": 4, "keep_end": 4},
        "phone": {"strategy": "mask", "mask_char": "*", "keep_start": 3, "keep_end": 4},
        "email": {"strategy": "mask", "mask_char": "*", "keep_start": 1, "keep_end": 0, "keep_domain": True},
        "name": {"strategy": "replace"},
        "address": {"strategy": "generalize"},
        "passport": {"strategy": "mask", "mask_char": "*", "keep_start": 1, "keep_end": 2},
        "driver_license": {"strategy": "mask", "mask_char": "*", "keep_start": 2, "keep_end": 2},
    }

    SCENARIO_STRATEGIES = {
        "display": {
            "id_card": {"strategy": "mask", "mask_char": "*", "keep_start": 3, "keep_end": 4},
            "bank_card": {"strategy": "mask", "mask_char": "*", "keep_start": 4, "keep_end": 4},
            "phone": {"strategy": "mask", "mask_char": "*", "keep_start": 3, "keep_end": 4},
            "email": {"strategy": "mask", "mask_char": "*", "keep_start": 1, "keep_domain": True},
            "name": {"strategy": "mask", "mask_char": "*", "keep_start": 1, "keep_end": 0},
        },
        "storage": {
            "id_card": {"strategy": "replace"},
            "bank_card": {"strategy": "replace"},
            "phone": {"strategy": "replace"},
            "email": {"strategy": "replace"},
            "name": {"strategy": "replace"},
            "address": {"strategy": "replace"},
        },
        "analysis": {
            "id_card": {"strategy": "generalize"},
            "bank_card": {"strategy": "generalize"},
            "phone": {"strategy": "generalize"},
            "address": {"strategy": "generalize"},
        },
        "strict": {
            "id_card": {"strategy": "delete"},
            "bank_card": {"strategy": "delete"},
            "phone": {"strategy": "delete"},
            "email": {"strategy": "delete"},
            "name": {"strategy": "delete"},
            "address": {"strategy": "delete"},
            "passport": {"strategy": "delete"},
            "driver_license": {"strategy": "delete"},
        },
    }

    VIRTUAL_VALUES = {
        "id_card": "110101199001011234",
        "bank_card": "6222021234567890123",
        "phone": "13800138000",
        "email": "example@email.com",
        "name": "张三",
        "address": "北京市朝阳区某某路某某号",
        "passport": "E12345678",
        "driver_license": "110101199001011234",
    }

    def __init__(self):
        self._detector = PIIDetector()
        logger.info("DataMasker initialized")

    def mask_text(
        self,
        text: str,
        scenario: str = "display",
        custom_strategies: Optional[Dict[str, Dict[str, Any]]] = None,
        pii_types: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        对文本进行脱敏处理

        Args:
            text: 待脱敏文本
            scenario: 脱敏场景(display/storage/analysis/strict)
            custom_strategies: 自定义脱敏策略，覆盖默认策略
            pii_types: 指定脱敏的PII类型，为None时脱敏所有类型

        Returns:
            脱敏结果，包含脱敏后文本、脱敏项列表和统计信息
        """
        if not text or not text.strip():
            return {"masked_text": text, "mask_items": [], "summary": {}}

        detect_result = self._detector.detect(text, pii_types)
        pii_items = detect_result.get("pii_items", [])

        if not pii_items:
            return {
                "masked_text": text,
                "mask_items": [],
                "summary": {"total_masked": 0, "type_counts": {}},
            }

        strategies = self._resolve_strategies(scenario, custom_strategies)

        pii_items.sort(key=lambda x: x["start"], reverse=True)

        masked_text = text
        mask_items = []

        for item in pii_items:
            pii_type = item["pii_type"]
            strategy_config = strategies.get(pii_type, {"strategy": "mask"})

            original_value = item["value"]
            masked_value = self._apply_strategy(original_value, pii_type, strategy_config)

            start = item["start"]
            end = item["end"]

            masked_text = masked_text[:start] + masked_value + masked_text[end:]

            mask_items.append({
                "pii_type": pii_type,
                "pii_label": item.get("pii_label", pii_type),
                "original_value": original_value,
                "masked_value": masked_value,
                "strategy": strategy_config["strategy"],
                "start": start,
                "end": end,
                "new_end": start + len(masked_value),
            })

        mask_items.sort(key=lambda x: x["start"])

        summary = self._generate_mask_summary(mask_items)

        return {
            "masked_text": masked_text,
            "mask_items": mask_items,
            "summary": summary,
        }

    def _resolve_strategies(
        self,
        scenario: str,
        custom_strategies: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """解析脱敏策略，合并场景策略和自定义策略"""
        strategies = dict(self.DEFAULT_STRATEGIES)

        scenario_config = self.SCENARIO_STRATEGIES.get(scenario, {})
        for pii_type, config in scenario_config.items():
            strategies[pii_type] = config

        if custom_strategies:
            for pii_type, config in custom_strategies.items():
                strategies[pii_type] = config

        return strategies

    def _apply_strategy(
        self,
        value: str,
        pii_type: str,
        strategy_config: Dict[str, Any],
    ) -> str:
        """应用脱敏策略"""
        strategy = strategy_config.get("strategy", "mask")

        if strategy == "mask":
            return self._mask_value(value, strategy_config)
        elif strategy == "replace":
            return self._replace_value(pii_type)
        elif strategy == "delete":
            return self._delete_value()
        elif strategy == "generalize":
            return self._generalize_value(value, pii_type)
        else:
            return self._mask_value(value, strategy_config)

    def _mask_value(self, value: str, config: Dict[str, Any]) -> str:
        """掩码脱敏：保留部分字符，其余用掩码字符替代"""
        mask_char = config.get("mask_char", "*")
        keep_start = config.get("keep_start", 0)
        keep_end = config.get("keep_end", 0)
        keep_domain = config.get("keep_domain", False)

        if keep_domain and "@" in value:
            local, domain = value.rsplit("@", 1)
            if keep_start > 0:
                masked_local = local[:keep_start] + mask_char * (len(local) - keep_start)
            else:
                masked_local = mask_char * len(local)
            return f"{masked_local}@{domain}"

        if len(value) <= keep_start + keep_end:
            return mask_char * len(value)

        masked_part = mask_char * (len(value) - keep_start - keep_end)
        result = value[:keep_start] + masked_part
        if keep_end > 0:
            result += value[-keep_end:]

        return result

    def _replace_value(self, pii_type: str) -> str:
        """替换脱敏：用虚拟值替换真实值"""
        return self.VIRTUAL_VALUES.get(pii_type, "[已替换]")

    @staticmethod
    def _delete_value() -> str:
        """删除脱敏：直接移除敏感信息"""
        return "[已删除]"

    def _generalize_value(self, value: str, pii_type: str) -> str:
        """泛化脱敏：将精确值泛化为范围值"""
        if pii_type == "id_card" and len(value) >= 6:
            return f"{value[:2]}省{value[:6]}地区"
        elif pii_type == "bank_card" and len(value) >= 6:
            return f"{value[:4]}****{value[-4:]}(银行卡)"
        elif pii_type == "phone" and len(value) >= 7:
            return f"{value[:3]}****{value[-4:]}(手机号)"
        elif pii_type == "email" and "@" in value:
            domain = value.rsplit("@", 1)[1]
            return f"***@{domain}"
        elif pii_type == "address":
            for suffix in ["市", "区", "县", "省"]:
                idx = value.find(suffix)
                if idx > 0:
                    return value[: idx + 1] + "***"
            return value[:3] + "***"
        elif pii_type == "name" and len(value) >= 1:
            return value[0] + "**"
        else:
            return value[:2] + "***"

    def _generate_mask_summary(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        """生成脱敏摘要"""
        type_counts = {}
        strategy_counts = {}

        for item in items:
            pii_type = item["pii_type"]
            type_counts[pii_type] = type_counts.get(pii_type, 0) + 1

            strategy = item.get("strategy", "mask")
            strategy_counts[strategy] = strategy_counts.get(strategy, 0) + 1

        return {
            "total_masked": len(items),
            "type_counts": type_counts,
            "strategy_counts": strategy_counts,
        }

    def get_strategies(self) -> Dict[str, Any]:
        """获取所有脱敏策略配置"""
        return {
            "default": self.DEFAULT_STRATEGIES,
            "scenarios": self.SCENARIO_STRATEGIES,
        }

    def get_scenarios(self) -> List[str]:
        """获取支持的脱敏场景列表"""
        return list(self.SCENARIO_STRATEGIES.keys())
