"""
文档有效期管理引擎

实现文档有效期的自动识别、到期提醒和过期处理，支持：
1. 有效期自动识别：从文档内容中识别合同期限/证照有效期/政策有效期等
2. 到期提醒：可配置提醒时间，支持多级提醒
3. 过期处理：过期文档自动归档/标记
4. 有效期类型覆盖：合同/证照/政策/资质/协议等多种文档类型

技术指标：
- 有效期自动识别率>85%
- 到期提醒准确率>95%
"""

import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger


class DocLifecycleManager(SingletonService):
    """
    文档有效期管理引擎

    处理流程：
    1. 文档内容分析：基于规则+LLM识别有效期信息
    2. 有效期提取：提取起始日期、截止日期、有效期时长
    3. 到期计算：根据有效期计算到期日期和剩余天数
    4. 提醒管理：配置提醒规则，生成到期提醒
    5. 过期处理：标记过期文档，触发归档/销毁流程
    """

    # 有效期识别模式
    EXPIRY_PATTERNS = [
        {
            "type": "date_range",
            "name": "日期范围",
            "patterns": [
                r"有效期[从自]?(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)[至到—\-~](\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"有效期限[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)[至到—\-~](\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"自(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)[起至到][至到](\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
            ],
        },
        {
            "type": "end_date",
            "name": "截止日期",
            "patterns": [
                r"有效期至[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"到期日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"截止日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"有效至[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"至(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)[止为]?",
            ],
        },
        {
            "type": "duration",
            "name": "有效时长",
            "patterns": [
                r"有效期[为共]?(\d+)年",
                r"有效期限[为共]?(\d+)年",
                r"合同期限[为共]?(\d+)年",
                r"期限[为共]?(\d+)年",
                r"有效期[为共]?(\d+)个?月",
                r"有效期限[为共]?(\d+)个?月",
                r"合同期限[为共]?(\d+)个?月",
                r"有效期[为共]?(\d+)天",
                r"有效期限[为共]?(\d+)天",
            ],
        },
        {
            "type": "contract_period",
            "name": "合同期限",
            "patterns": [
                r"合同期限[：:]\s*自(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)[起至到][至到](\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"履约期限[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)[至到—\-~](\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"服务期限[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)[至到—\-~](\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
            ],
        },
        {
            "type": "license_expiry",
            "name": "证照有效期",
            "patterns": [
                r"有效期至[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"证照有效期[至到][：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"资质有效期[至到][：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"许可有效期[至到][：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"年检有效期[至到][：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
            ],
        },
        {
            "type": "policy_expiry",
            "name": "政策有效期",
            "patterns": [
                r"本[规定办法通知意见][自从](\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)[起施行]",
                r"施行日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                r"本[规定办法通知][自从](\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)[起实施]",
                r"有效期[至到](\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
            ],
        },
    ]

    # 文档类型与有效期关联
    DOC_TYPE_EXPIRY_MAP = {
        "contract": {"name": "合同", "default_duration_days": 365, "reminder_days": [30, 15, 7, 3]},
        "license": {"name": "证照", "default_duration_days": 365, "reminder_days": [90, 60, 30, 15]},
        "policy": {"name": "政策", "default_duration_days": 730, "reminder_days": [60, 30, 15]},
        "qualification": {"name": "资质", "default_duration_days": 1095, "reminder_days": [180, 90, 30]},
        "agreement": {"name": "协议", "default_duration_days": 365, "reminder_days": [30, 15, 7]},
        "certificate": {"name": "证书", "default_duration_days": 730, "reminder_days": [90, 60, 30]},
    }

    # 默认提醒配置
    DEFAULT_REMINDER_DAYS = [30, 15, 7, 3]

    def initialize(self):
        self._llm_client = None
        self._reminders: List[Dict] = []
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception:
            logger.warning("LLMClient not available, rule-based expiry detection only")
        logger.info("DocLifecycleManager initialized")

    def detect_expiry(
        self,
        text: str,
        doc_type: Optional[str] = None,
        sign_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        从文档内容中识别有效期信息

        Args:
            text: 文档文本内容
            doc_type: 文档类型(contract/license/policy/qualification/agreement/certificate)
            sign_date: 签署日期，用于计算时长型有效期的截止日期

        Returns:
            有效期识别结果，包含起始日期、截止日期、有效期类型、剩余天数等
        """
        start_time = time.time()

        expiry_info = self._extract_expiry_by_rules(text, sign_date)

        if not expiry_info.get("expiry_date") and self._llm_client:
            llm_result = self._extract_expiry_by_llm(text, doc_type)
            if llm_result.get("expiry_date"):
                expiry_info = llm_result

        if expiry_info.get("expiry_date"):
            expiry_date = self._parse_date(expiry_info["expiry_date"])
            if expiry_date:
                now = datetime.now(timezone.utc)
                remaining_days = (expiry_date - now).days
                expiry_info["remaining_days"] = remaining_days
                expiry_info["is_expired"] = remaining_days < 0
                expiry_info["is_expiring_soon"] = 0 <= remaining_days <= 30
                expiry_info["status"] = self._calculate_status(remaining_days)

        expiry_info["doc_type"] = doc_type or self._detect_doc_type(text)
        expiry_info["detection_time"] = round(time.time() - start_time, 3)

        logger.info(
            "Expiry detection: type=%s, expiry=%s, remaining=%d days",
            expiry_info.get("doc_type"), expiry_info.get("expiry_date"),
            expiry_info.get("remaining_days", -1),
        )
        return expiry_info

    def batch_detect_expiry(
        self,
        documents: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        批量识别文档有效期

        Args:
            documents: 文档列表，每个包含{text, doc_id, doc_type, sign_date}

        Returns:
            批量识别结果
        """
        start_time = time.time()
        results = []
        detected_count = 0

        for doc in documents:
            text = doc.get("text", "")
            doc_id = doc.get("doc_id", "unknown")
            doc_type = doc.get("doc_type")
            sign_date = doc.get("sign_date")

            expiry_info = self.detect_expiry(text, doc_type=doc_type, sign_date=sign_date)
            expiry_info["doc_id"] = doc_id

            results.append(expiry_info)
            if expiry_info.get("expiry_date"):
                detected_count += 1

        total = len(documents)
        detection_rate = detected_count / total if total > 0 else 0

        sorted_results = sorted(
            results,
            key=lambda x: x.get("remaining_days", 9999),
        )

        return {
            "results": sorted_results,
            "summary": {
                "total_documents": total,
                "detected_expiry": detected_count,
                "detection_rate": round(detection_rate, 4),
                "expired_count": sum(1 for r in results if r.get("is_expired")),
                "expiring_soon_count": sum(1 for r in results if r.get("is_expiring_soon")),
                "active_count": sum(
                    1 for r in results
                    if r.get("expiry_date") and not r.get("is_expired") and not r.get("is_expiring_soon")
                ),
            },
            "processing_time": round(time.time() - start_time, 3),
        }

    def generate_reminders(
        self,
        documents: List[Dict[str, Any]],
        reminder_days: Optional[List[int]] = None,
        reference_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        生成到期提醒

        Args:
            documents: 文档列表，每个包含{text, doc_id, doc_type, doc_name}
            reminder_days: 提前提醒天数列表，如[30, 15, 7, 3]
            reference_date: 参考日期，默认为当前日期

        Returns:
            到期提醒列表
        """
        start_time = time.time()

        if reference_date:
            ref_date = self._parse_date(reference_date)
            if not ref_date:
                ref_date = datetime.now(timezone.utc)
        else:
            ref_date = datetime.now(timezone.utc)

        if not reminder_days:
            reminder_days = self.DEFAULT_REMINDER_DAYS

        reminders = []
        for doc in documents:
            text = doc.get("text", "")
            doc_id = doc.get("doc_id", "unknown")
            doc_name = doc.get("doc_name", "unknown")
            doc_type = doc.get("doc_type")

            expiry_info = self.detect_expiry(text, doc_type=doc_type)
            expiry_date_str = expiry_info.get("expiry_date")

            if not expiry_date_str:
                continue

            expiry_date = self._parse_date(expiry_date_str)
            if not expiry_date:
                continue

            remaining_days = (expiry_date - ref_date).days

            type_config = self.DOC_TYPE_EXPIRY_MAP.get(doc_type or "", {})
            type_reminder_days = type_config.get("reminder_days", reminder_days)

            for days in sorted(type_reminder_days):
                if remaining_days <= days and remaining_days >= 0:
                    urgency = self._calculate_urgency(remaining_days)
                    reminders.append({
                        "doc_id": doc_id,
                        "doc_name": doc_name,
                        "doc_type": doc_type or "unknown",
                        "doc_type_name": type_config.get("name", "未知"),
                        "expiry_date": expiry_date_str,
                        "remaining_days": remaining_days,
                        "reminder_level": days,
                        "urgency": urgency,
                        "message": self._generate_reminder_message(
                            doc_name, type_config.get("name", "文档"),
                            expiry_date_str, remaining_days,
                        ),
                    })
                    break

            if remaining_days < 0:
                reminders.append({
                    "doc_id": doc_id,
                    "doc_name": doc_name,
                    "doc_type": doc_type or "unknown",
                    "doc_type_name": type_config.get("name", "未知"),
                    "expiry_date": expiry_date_str,
                    "remaining_days": remaining_days,
                    "reminder_level": 0,
                    "urgency": "expired",
                    "message": f"【已过期】{doc_name}({type_config.get('name', '文档')})已于{expiry_date_str}过期，请及时处理",
                })

        sorted_reminders = sorted(reminders, key=lambda x: x["remaining_days"])

        return {
            "reminders": sorted_reminders,
            "reference_date": ref_date.isoformat(),
            "total_reminders": len(reminders),
            "expired_count": sum(1 for r in reminders if r["urgency"] == "expired"),
            "urgent_count": sum(1 for r in reminders if r["urgency"] == "urgent"),
            "warning_count": sum(1 for r in reminders if r["urgency"] == "warning"),
            "normal_count": sum(1 for r in reminders if r["urgency"] == "normal"),
            "processing_time": round(time.time() - start_time, 3),
        }

    def get_doc_types(self) -> List[Dict[str, Any]]:
        """获取支持的文档类型及其有效期配置"""
        return [
            {
                "key": key,
                "name": config["name"],
                "default_duration_days": config["default_duration_days"],
                "reminder_days": config["reminder_days"],
            }
            for key, config in self.DOC_TYPE_EXPIRY_MAP.items()
        ]

    def _extract_expiry_by_rules(
        self,
        text: str,
        sign_date: Optional[str] = None,
    ) -> Dict[str, Any]:
        """基于规则提取有效期信息"""
        result = {
            "start_date": None,
            "expiry_date": None,
            "duration": None,
            "expiry_type": None,
            "detection_method": "rule",
        }

        for pattern_group in self.EXPIRY_PATTERNS:
            for pattern in pattern_group["patterns"]:
                match = re.search(pattern, text)
                if not match:
                    continue

                groups = match.groups()

                if pattern_group["type"] in ("date_range", "contract_period"):
                    result["start_date"] = self._normalize_date(groups[0])
                    result["expiry_date"] = self._normalize_date(groups[1])
                    result["expiry_type"] = pattern_group["type"]
                    return result

                elif pattern_group["type"] in ("end_date", "license_expiry", "policy_expiry"):
                    result["expiry_date"] = self._normalize_date(groups[0])
                    result["expiry_type"] = pattern_group["type"]
                    return result

                elif pattern_group["type"] == "duration":
                    duration_str = match.group(0)
                    duration_value = int(groups[0])
                    result["expiry_type"] = "duration"

                    if "年" in duration_str:
                        result["duration"] = {"value": duration_value, "unit": "year", "days": duration_value * 365}
                    elif "月" in duration_str or "个月" in duration_str:
                        result["duration"] = {"value": duration_value, "unit": "month", "days": duration_value * 30}
                    elif "天" in duration_str:
                        result["duration"] = {"value": duration_value, "unit": "day", "days": duration_value}

                    if result["duration"]:
                        base_date = self._parse_date(sign_date) if sign_date else datetime.now(timezone.utc)
                        if "年" in duration_str:
                            expiry = base_date + timedelta(days=duration_value * 365)
                        elif "月" in duration_str or "个月" in duration_str:
                            expiry = base_date + timedelta(days=duration_value * 30)
                        else:
                            expiry = base_date + timedelta(days=duration_value)
                        result["start_date"] = self._format_date(base_date)
                        result["expiry_date"] = self._format_date(expiry)

                    return result

        return result

    def _extract_expiry_by_llm(
        self,
        text: str,
        doc_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """使用LLM提取有效期信息"""
        if not self._llm_client:
            return {}

        type_hint = ""
        if doc_type and doc_type in self.DOC_TYPE_EXPIRY_MAP:
            type_hint = f"文档类型为{self.DOC_TYPE_EXPIRY_MAP[doc_type]['name']}。"

        prompt = f"""请从以下文本中提取有效期信息。{type_hint}

需要提取：
1. 起始日期(start_date)：格式YYYY-MM-DD
2. 截止日期(expiry_date)：格式YYYY-MM-DD
3. 有效期时长(duration)：如"3年"、"6个月"

文本内容：
{text[:2000]}

请以JSON格式返回，例如：{{"start_date": "2024-01-01", "expiry_date": "2027-01-01", "duration": "3年"}}
如果未找到相关信息，对应字段返回null。仅返回JSON。"""

        try:
            import json
            response = self._llm_client.generate(prompt, max_tokens=200)
            result = json.loads(response.strip())
            return {
                "start_date": result.get("start_date"),
                "expiry_date": result.get("expiry_date"),
                "duration": result.get("duration"),
                "expiry_type": "llm_extracted",
                "detection_method": "llm",
            }
        except Exception as e:
            logger.warning("LLM expiry extraction failed: %s", str(e))
            return {}

    def _detect_doc_type(self, text: str) -> str:
        """基于文本内容自动检测文档类型"""
        type_keywords = {
            "contract": ["合同", "协议", "甲方", "乙方", "签订", "履约"],
            "license": ["证照", "许可证", "执照", "营业执照", "经营许可"],
            "policy": ["规定", "办法", "通知", "意见", "施行", "实施"],
            "qualification": ["资质", "认证", "资格证书", "等级证书"],
            "agreement": ["协议", "约定", "合作", "框架协议"],
            "certificate": ["证书", "证明", "合格证", "检验报告"],
        }

        scores = {}
        for doc_type, keywords in type_keywords.items():
            score = sum(1 for kw in keywords if kw in text)
            scores[doc_type] = score

        if not scores or max(scores.values()) == 0:
            return "contract"

        return max(scores, key=scores.get)

    def _normalize_date(self, date_str: str) -> str:
        """将各种日期格式标准化为YYYY-MM-DD"""
        if not date_str:
            return ""

        date_str = date_str.strip()
        date_str = re.sub(r"[年月]", "-", date_str)
        date_str = re.sub(r"日", "", date_str)
        date_str = date_str.replace("/", "-")

        parts = date_str.split("-")
        if len(parts) == 3:
            year = parts[0].strip()
            month = parts[1].strip().zfill(2)
            day = parts[2].strip().zfill(2)
            return f"{year}-{month}-{day}"

        return date_str

    def _parse_date(self, date_str: str) -> Optional[datetime]:
        """解析日期字符串为datetime对象"""
        if not date_str:
            return None

        normalized = self._normalize_date(date_str)

        for fmt in ["%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"]:
            try:
                return datetime.strptime(normalized, fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue

        return None

    def _format_date(self, dt: datetime) -> str:
        """格式化日期为字符串"""
        return dt.strftime("%Y-%m-%d")

    def _calculate_status(self, remaining_days: int) -> str:
        """根据剩余天数计算文档状态"""
        if remaining_days < 0:
            return "expired"
        elif remaining_days <= 7:
            return "critical"
        elif remaining_days <= 30:
            return "expiring_soon"
        elif remaining_days <= 90:
            return "warning"
        else:
            return "active"

    def _calculate_urgency(self, remaining_days: int) -> str:
        """计算提醒紧急程度"""
        if remaining_days < 0:
            return "expired"
        elif remaining_days <= 3:
            return "urgent"
        elif remaining_days <= 15:
            return "warning"
        else:
            return "normal"

    def _generate_reminder_message(
        self,
        doc_name: str,
        doc_type_name: str,
        expiry_date: str,
        remaining_days: int,
    ) -> str:
        """生成提醒消息"""
        if remaining_days < 0:
            return f"【已过期】{doc_name}({doc_type_name})已于{expiry_date}过期，请及时处理"
        elif remaining_days == 0:
            return f"【今日到期】{doc_name}({doc_type_name})今日到期，请立即处理"
        elif remaining_days <= 3:
            return f"【紧急】{doc_name}({doc_type_name})将于{remaining_days}天后({expiry_date})到期，请尽快处理"
        elif remaining_days <= 15:
            return f"【提醒】{doc_name}({doc_type_name})将于{remaining_days}天后({expiry_date})到期，请安排续期"
        else:
            return f"【预告】{doc_name}({doc_type_name})将于{remaining_days}天后({expiry_date})到期"
