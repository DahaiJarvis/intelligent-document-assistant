"""
征信报告结构化解析器

从个人/企业征信报告文本中提取核心字段，生成结构化JSON数据。

核心设计理念：
1. 模板匹配：基于征信报告标准格式进行区域定位
2. 字段提取：正则模式+LLM辅助提取关键字段
3. 信用评估：基于提取数据自动生成信用评估摘要
4. 风险标注：标注逾期、欠税、强制执行等负面记录

解析流程：
1. 报告类型识别 -> 2. 区域分割 -> 3. 字段提取 -> 4. 信用评估 -> 5. 风险标注
"""

import json
import re
from typing import Any, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger


class CreditReportParser(SingletonService):
    """
    征信报告结构化解析器

    支持个人征信报告和企业征信报告的结构化提取：
    - 个人征信：基本信息、贷款汇总、信用卡汇总、查询记录、公共记录
    - 企业征信：基本信息、贷款汇总、担保汇总、信用评级

    提取准确率目标>90%。
    """

    def initialize(self):
        from app.core.financial_ontology import FinancialOntology
        self._ontology = FinancialOntology()
        self._llm_client = None
        self._init_llm_client()
        logger.info("CreditReportParser initialized")

    def _init_llm_client(self) -> None:
        """初始化LLM客户端"""
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception as e:
            logger.warning("Failed to init LLM client for credit parser: %s", str(e))
            self._llm_client = None

    def parse_credit_report(self, text: str, report_type: Optional[str] = None) -> Dict[str, Any]:
        """
        解析征信报告

        Args:
            text: 征信报告文本
            report_type: 报告类型(personal_credit/enterprise_credit)，为None时自动识别

        Returns:
            结构化征信数据
        """
        if not text or not text.strip():
            return {"error": "征信报告文本为空", "sections": {}, "assessment": {}}

        if report_type is None:
            report_type = self._detect_report_type(text)

        sections = self._extract_sections(text, report_type)

        assessment = self._generate_credit_assessment(sections, report_type)

        risk_flags = self._detect_risk_flags(sections, report_type)

        return {
            "report_type": report_type,
            "report_type_label": self._ontology.get_credit_report_fields(report_type).get("label", report_type),
            "sections": sections,
            "assessment": assessment,
            "risk_flags": risk_flags,
        }

    def _detect_report_type(self, text: str) -> str:
        """
        自动检测征信报告类型

        基于关键词判断是个人征信还是企业征信。
        """
        enterprise_keywords = ["企业信用报告", "企业名称", "统一社会信用代码", "法定代表人", "注册资本"]
        personal_keywords = ["个人信用报告", "姓名", "证件类型", "证件号码", "婚姻状况"]

        enterprise_score = sum(1 for kw in enterprise_keywords if kw in text)
        personal_score = sum(1 for kw in personal_keywords if kw in text)

        if enterprise_score > personal_score:
            return "enterprise_credit"
        elif personal_score > enterprise_score:
            return "personal_credit"

        if re.search(r"公司|集团|企业|有限", text[:500]):
            return "enterprise_credit"
        return "personal_credit"

    def _extract_sections(
        self, text: str, report_type: str
    ) -> Dict[str, Any]:
        """
        提取征信报告各区域数据

        按征信报告标准格式分割区域，逐区域提取字段。
        """
        report_fields = self._ontology.get_credit_report_fields(report_type)
        if not report_fields:
            return {}

        sections_def = report_fields.get("sections", {})
        result = {}

        for section_key, section_def in sections_def.items():
            fields = section_def.get("fields", {})
            section_label = section_def.get("label", section_key)

            section_text = self._locate_section(text, section_label)

            extracted_fields = {}
            for field_key, field_def in fields.items():
                value = self._extract_field_from_text(
                    section_text or text, field_def["label"], field_def.get("type", "text")
                )
                if value is not None:
                    extracted_fields[field_key] = {
                        "label": field_def["label"],
                        "value": value,
                        "type": field_def.get("type", "text"),
                    }

            if self._llm_client and not self._llm_client._mock_mode:
                llm_fields = self._llm_extract_section(
                    section_text or text, section_label, fields
                )
                for k, v in llm_fields.items():
                    if k not in extracted_fields:
                        extracted_fields[k] = v

            result[section_key] = {
                "label": section_label,
                "fields": extracted_fields,
                "completeness": self._calculate_completeness(extracted_fields, fields),
            }

        return result

    def _locate_section(self, text: str, section_label: str) -> Optional[str]:
        """
        定位征信报告中指定区域的内容

        基于区域标题和常见分隔模式进行定位。
        """
        section_markers = [
            rf"{re.escape(section_label)}[：:\s]*\n",
            rf"【{re.escape(section_label)}】",
            rf"{re.escape(section_label)}\s*$",
        ]

        for pattern in section_markers:
            match = re.search(pattern, text, re.MULTILINE)
            if match:
                start = match.end()
                next_section = re.search(
                    r"\n\s*(?:【[^】]+】|[^\n]{2,10}[：:]\s*\n)",
                    text[start:],
                )
                end = start + next_section.start() if next_section else len(text)
                return text[start:end].strip()

        return None

    def _extract_field_from_text(
        self, text: str, field_label: str, field_type: str
    ) -> Optional[Any]:
        """
        从文本中提取指定字段的值

        支持多种征信报告格式：
        - "字段名：值"
        - "字段名  值"
        - "字段名：xxx万元"
        """
        escaped = re.escape(field_label)

        patterns = [
            rf"{escaped}\s*[：:]\s*([^\n，。；\s]+)",
            rf"{escaped}\s+([\S]+)",
        ]

        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                raw = match.group(1).strip()
                parsed = self._parse_field_value(raw, field_type)
                if parsed is not None:
                    return parsed

        return None

    def _parse_field_value(self, raw: str, field_type: str) -> Optional[Any]:
        """根据字段类型解析原始值"""
        if not raw or raw in ("-", "--", "无", "N/A", "null"):
            return None

        if field_type == "amount":
            return self._parse_amount(raw)
        elif field_type == "integer":
            cleaned = re.sub(r"[,，\s]", "", raw)
            try:
                return int(float(cleaned))
            except (ValueError, TypeError):
                return None
        elif field_type == "boolean":
            return raw in ("是", "有", "Y", "yes", "true", "1")
        elif field_type == "date":
            date_match = re.search(r"\d{4}[-/年]\d{1,2}[-/月]\d{1,2}[日]?", raw)
            if date_match:
                return date_match.group()
            return raw
        elif field_type == "id_number":
            id_match = re.search(r"[\dXx]{15,18}", raw)
            if id_match:
                return id_match.group()
            return raw
        else:
            return raw.strip()

    def _parse_amount(self, raw: str) -> Optional[float]:
        """解析金额字符串"""
        if not raw:
            return None

        cleaned = raw.replace(",", "").replace("，", "").strip()

        multiplier = 1.0
        if "亿" in cleaned:
            multiplier = 100000000.0
            cleaned = cleaned.replace("亿", "")
        elif "万" in cleaned:
            multiplier = 10000.0
            cleaned = cleaned.replace("万", "")

        cleaned = cleaned.replace("元", "").replace("人民币", "").strip()

        try:
            value = float(cleaned) * multiplier
            return round(value, 2)
        except (ValueError, TypeError):
            return None

    def _llm_extract_section(
        self,
        text: str,
        section_label: str,
        fields: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        基于LLM的区域字段提取

        补充规则提取遗漏的字段。
        """
        field_list = [f"{k}({v['label']})" for k, v in fields.items()]
        fields_desc = "、".join(field_list)

        prompt = f"""请从以下征信报告文本的"{section_label}"区域中提取关键字段值。

需要提取的字段：{fields_desc}

请以JSON格式输出，key为字段编码，value为对应值。
金额类字段统一为元为单位的数字，整数类字段输出整数，布尔类输出true/false。
如果某个字段在文本中未找到，对应value设为null。

仅输出JSON对象，不要输出其他内容。

文本内容：
{text[:3000]}"""

        try:
            response = self._llm_client.chat(prompt)
            return self._parse_llm_section(response, fields)
        except Exception as e:
            logger.warning("LLM section extraction failed: %s", str(e))
            return {}

    def _parse_llm_section(
        self, response: str, fields: Dict[str, Any]
    ) -> Dict[str, Any]:
        """解析LLM区域提取结果"""
        try:
            json_match = re.search(r"\{.*\}", response, re.DOTALL)
            if not json_match:
                return {}

            data = json.loads(json_match.group())
            result = {}

            for field_key, field_def in fields.items():
                if field_key in data and data[field_key] is not None:
                    result[field_key] = {
                        "label": field_def["label"],
                        "value": data[field_key],
                        "type": field_def.get("type", "text"),
                        "source": "llm",
                    }

            return result
        except (json.JSONDecodeError, KeyError) as e:
            logger.warning("Failed to parse LLM section response: %s", str(e))
            return {}

    def _calculate_completeness(
        self, extracted: Dict[str, Any], field_defs: Dict[str, Any]
    ) -> float:
        """计算字段提取完整度"""
        if not field_defs:
            return 0.0

        required_fields = {k for k, v in field_defs.items() if v.get("required", False)}
        if not required_fields:
            return 1.0

        extracted_required = sum(1 for k in required_fields if k in extracted)
        return round(extracted_required / len(required_fields), 2)

    def _generate_credit_assessment(
        self, sections: Dict[str, Any], report_type: str
    ) -> Dict[str, Any]:
        """
        生成信用评估摘要

        基于提取的征信数据自动评估信用状况。
        """
        assessment = {
            "credit_score_estimate": None,
            "risk_level": "normal",
            "risk_label": "正常",
            "key_findings": [],
            "warnings": [],
        }

        if report_type == "personal_credit":
            self._assess_personal_credit(sections, assessment)
        else:
            self._assess_enterprise_credit(sections, assessment)

        return assessment

    def _assess_personal_credit(
        self, sections: Dict[str, Any], assessment: Dict[str, Any]
    ) -> None:
        """评估个人信用状况"""
        loan_summary = sections.get("loan_summary", {}).get("fields", {})
        card_summary = sections.get("credit_card_summary", {}).get("fields", {})
        public_record = sections.get("public_record", {}).get("fields", {})
        inquiry_summary = sections.get("inquiry_summary", {}).get("fields", {})

        overdue_loans = self._get_value(loan_summary, "overdue_loan_count", 0)
        overdue_cards = self._get_value(card_summary, "overdue_card_count", 0)
        has_enforcement = self._get_value(public_record, "has_enforcement", False)
        has_tax_arrears = self._get_value(public_record, "has_tax_arrears", False)
        has_civil_judgment = self._get_value(public_record, "has_civil_judgment", False)

        score = 100
        findings = []
        warnings = []

        if overdue_loans > 0:
            deduction = min(overdue_loans * 10, 30)
            score -= deduction
            findings.append(f"存在{overdue_loans}笔逾期贷款记录")
            warnings.append("逾期贷款记录将影响信用评估")

        if overdue_cards > 0:
            deduction = min(overdue_cards * 5, 20)
            score -= deduction
            findings.append(f"存在{overdue_cards}张逾期信用卡")
            warnings.append("信用卡逾期记录将影响信用评估")

        if has_enforcement:
            score -= 20
            findings.append("存在强制执行记录")
            warnings.append("强制执行记录为严重负面信息")

        if has_tax_arrears:
            score -= 10
            findings.append("存在欠税记录")

        if has_civil_judgment:
            score -= 10
            findings.append("存在民事判决记录")

        recent_inquiries = self._get_value(inquiry_summary, "recent_3m_inquiry_count", 0)
        if recent_inquiries > 6:
            score -= 5
            findings.append(f"近3个月查询次数较多({recent_inquiries}次)")
            warnings.append("频繁查询可能表明资金需求紧张")

        total_credit = self._get_value(card_summary, "total_credit_limit", 0)
        used_credit = self._get_value(card_summary, "used_credit_limit", 0)
        if total_credit > 0:
            utilization = used_credit / total_credit
            if utilization > 0.8:
                score -= 5
                findings.append(f"信用卡使用率较高({utilization:.0%})")
                warnings.append("信用卡使用率过高可能影响信用评估")

        score = max(score, 0)
        assessment["credit_score_estimate"] = score

        if score >= 80:
            assessment["risk_level"] = "low"
            assessment["risk_label"] = "低风险"
        elif score >= 60:
            assessment["risk_level"] = "medium"
            assessment["risk_label"] = "中等风险"
        else:
            assessment["risk_level"] = "high"
            assessment["risk_label"] = "高风险"

        assessment["key_findings"] = findings
        assessment["warnings"] = warnings

    def _assess_enterprise_credit(
        self, sections: Dict[str, Any], assessment: Dict[str, Any]
    ) -> None:
        """评估企业信用状况"""
        loan_summary = sections.get("loan_summary", {}).get("fields", {})
        guarantee_summary = sections.get("guarantee_summary", {}).get("fields", {})
        credit_rating = sections.get("credit_rating", {}).get("fields", {})

        overdue_loans = self._get_value(loan_summary, "overdue_loan_count", 0)
        npl_count = self._get_value(loan_summary, "non_performing_loan_count", 0)
        guarantee_amount = self._get_value(guarantee_summary, "total_guarantee_amount", 0)
        external_rating = self._get_value(credit_rating, "external_rating", None)

        score = 100
        findings = []
        warnings = []

        if overdue_loans > 0:
            deduction = min(overdue_loans * 10, 30)
            score -= deduction
            findings.append(f"存在{overdue_loans}笔逾期贷款")
            warnings.append("逾期贷款记录将影响企业信用评估")

        if npl_count > 0:
            deduction = min(npl_count * 15, 40)
            score -= deduction
            findings.append(f"存在{npl_count}笔不良贷款")
            warnings.append("不良贷款为严重负面信息")

        if guarantee_amount > 0:
            findings.append(f"担保金额合计{guarantee_amount}元")
            if guarantee_amount > 100000000:
                warnings.append("担保金额较大，需关注代偿风险")

        if external_rating:
            findings.append(f"外部信用评级：{external_rating}")
            rating_risk = {"AAA": 0, "AA": 0, "A": 5, "BBB": 10, "BB": 20, "B": 30}
            for prefix, deduction in rating_risk.items():
                if external_rating.startswith(prefix):
                    score -= deduction
                    break

        score = max(score, 0)
        assessment["credit_score_estimate"] = score

        if score >= 80:
            assessment["risk_level"] = "low"
            assessment["risk_label"] = "低风险"
        elif score >= 60:
            assessment["risk_level"] = "medium"
            assessment["risk_label"] = "中等风险"
        else:
            assessment["risk_level"] = "high"
            assessment["risk_label"] = "高风险"

        assessment["key_findings"] = findings
        assessment["warnings"] = warnings

    def _get_value(
        self, fields: Dict[str, Any], key: str, default: Any = None
    ) -> Any:
        """从字段字典中获取值"""
        field = fields.get(key)
        if field and isinstance(field, dict) and "value" in field:
            return field["value"]
        return default

    def _detect_risk_flags(
        self, sections: Dict[str, Any], report_type: str
    ) -> List[Dict[str, Any]]:
        """
        检测征信报告中的风险标记

        标注逾期、欠税、强制执行等负面记录。
        """
        flags = []

        loan_summary = sections.get("loan_summary", {}).get("fields", {})
        overdue_loans = self._get_value(loan_summary, "overdue_loan_count", 0)
        if overdue_loans and overdue_loans > 0:
            flags.append({
                "type": "overdue_loan",
                "level": "high" if overdue_loans > 2 else "medium",
                "description": f"存在{overdue_loans}笔逾期贷款",
                "section": "loan_summary",
            })

        if report_type == "personal_credit":
            card_summary = sections.get("credit_card_summary", {}).get("fields", {})
            overdue_cards = self._get_value(card_summary, "overdue_card_count", 0)
            if overdue_cards and overdue_cards > 0:
                flags.append({
                    "type": "overdue_card",
                    "level": "medium",
                    "description": f"存在{overdue_cards}张逾期信用卡",
                    "section": "credit_card_summary",
                })

            public_record = sections.get("public_record", {}).get("fields", {})
            if self._get_value(public_record, "has_enforcement", False):
                flags.append({
                    "type": "enforcement",
                    "level": "high",
                    "description": "存在强制执行记录",
                    "section": "public_record",
                })
            if self._get_value(public_record, "has_tax_arrears", False):
                flags.append({
                    "type": "tax_arrears",
                    "level": "high",
                    "description": "存在欠税记录",
                    "section": "public_record",
                })
            if self._get_value(public_record, "has_civil_judgment", False):
                flags.append({
                    "type": "civil_judgment",
                    "level": "medium",
                    "description": "存在民事判决记录",
                    "section": "public_record",
                })
        else:
            loan_summary = sections.get("loan_summary", {}).get("fields", {})
            npl_count = self._get_value(loan_summary, "non_performing_loan_count", 0)
            if npl_count and npl_count > 0:
                flags.append({
                    "type": "non_performing_loan",
                    "level": "high",
                    "description": f"存在{npl_count}笔不良贷款",
                    "section": "loan_summary",
                })

        return flags
