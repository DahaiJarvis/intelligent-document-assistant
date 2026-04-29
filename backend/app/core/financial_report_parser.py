"""
财报智能解析器

从财务报告PDF/文本中提取三大报表（资产负债表/利润表/现金流量表）关键字段，
自动计算财务比率，并进行异常检测。

核心设计理念：
1. 表格结构化提取：基于表格模式匹配和LLM辅助提取财务数据
2. 字段智能映射：将报表中的中文列名映射到标准字段编码
3. 比率自动计算：基于提取的原始数据自动计算财务比率
4. 异常检测：基于行业基准值检测异常财务指标

解析流程：
1. 报表识别 -> 2. 表格提取 -> 3. 字段映射 -> 4. 数值解析 -> 5. 比率计算 -> 6. 异常检测
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger


class FinancialReportParser(SingletonService):
    """
    财报智能解析器

    从财务报告文本中提取三大报表关键字段，支持：
    - 资产负债表：资产/负债/权益类15+关键字段
    - 利润表：收入/成本/利润类11+关键字段
    - 现金流量表：经营/投资/筹资现金流6+关键字段
    - 财务比率自动计算：偿债能力/盈利能力/运营能力
    - 异常指标检测：基于行业基准值
    """

    def initialize(self):
        from app.core.financial_ontology import FinancialOntology
        self._ontology = FinancialOntology()
        self._llm_client = None
        self._init_llm_client()
        logger.info("FinancialReportParser initialized")

    def _init_llm_client(self) -> None:
        """初始化LLM客户端"""
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception as e:
            logger.warning("Failed to init LLM client for report parser: %s", str(e))
            self._llm_client = None

    def parse_report(self, text: str, report_type: Optional[str] = None) -> Dict[str, Any]:
        """
        解析财务报告

        Args:
            text: 财务报告文本
            report_type: 报告类型提示，为None时自动识别

        Returns:
            解析结果，包含提取的字段值、财务比率、异常指标
        """
        if not text or not text.strip():
            return {"error": "报告文本为空", "statements": {}, "ratios": {}, "anomalies": []}

        detected_type = report_type or self._detect_report_type(text)

        unit_multiplier = self._detect_unit_multiplier(text)

        statements = self._extract_all_statements(text, detected_type, unit_multiplier)

        ratios = self._calculate_financial_ratios(statements)

        anomalies = self._detect_anomalies(statements, ratios)

        return {
            "report_type": detected_type,
            "statements": statements,
            "ratios": ratios,
            "anomalies": anomalies,
            "summary": self._generate_summary(statements, ratios, anomalies),
        }

    def _detect_report_type(self, text: str) -> str:
        """
        自动检测报告类型

        基于关键词判断文本包含哪些报表。
        """
        types_found = []

        if re.search(r"资产负债表|资产总计|负债合计|所有者权益", text):
            types_found.append("balance_sheet")
        if re.search(r"利润表|损益表|营业收入|净利润|利润总额", text):
            types_found.append("income_statement")
        if re.search(r"现金流量表|经营活动.*现金|投资活动.*现金|筹资活动.*现金", text):
            types_found.append("cash_flow_statement")

        if not types_found:
            if "资产" in text and "负债" in text:
                types_found.append("balance_sheet")
            elif "收入" in text and "利润" in text:
                types_found.append("income_statement")
            elif "现金流" in text:
                types_found.append("cash_flow_statement")

        return ",".join(types_found) if types_found else "unknown"

    def _detect_unit_multiplier(self, text: str) -> float:
        """
        检测报表文本中的单位声明，返回乘数因子

        例如"单位：万元"表示所有数值需要乘以10000转换为元。
        """
        unit_match = re.search(r"单位[：:]\s*(亿元|万元|千元|元)", text)
        if unit_match:
            unit = unit_match.group(1)
            multipliers = {"亿元": 100000000.0, "万元": 10000.0, "千元": 1000.0, "元": 1.0}
            return multipliers.get(unit, 1.0)
        return 1.0

    def _extract_all_statements(
        self, text: str, report_type: str, unit_multiplier: float = 1.0
    ) -> Dict[str, Any]:
        """
        提取所有报表字段

        先尝试规则提取，再通过LLM补充遗漏字段。
        """
        statements = {}

        type_list = [t.strip() for t in report_type.split(",")]

        for st_type in type_list:
            if st_type not in ("balance_sheet", "income_statement", "cash_flow_statement"):
                continue

            field_defs = self._ontology.get_statement_fields(st_type)
            if not field_defs:
                continue

            rule_result = self._rule_based_extract(text, st_type, field_defs, unit_multiplier)

            if self._llm_client and not self._llm_client._mock_mode:
                llm_result = self._llm_extract(text, st_type, field_defs)
                rule_result = self._merge_extract_results(rule_result, llm_result)

            statements[st_type] = {
                "label": field_defs.get("label", st_type),
                "fields": rule_result,
                "completeness": self._calculate_completeness(rule_result, field_defs),
            }

        return statements

    def _rule_based_extract(
        self,
        text: str,
        statement_type: str,
        field_defs: Dict[str, Any],
        unit_multiplier: float = 1.0,
    ) -> Dict[str, Any]:
        """
        基于规则的字段提取

        通过正则模式匹配报表中的字段名和对应数值。
        """
        fields = field_defs.get("fields", {})
        result = {}

        for field_key, field_def in fields.items():
            label = field_def["label"]
            value = self._extract_field_value(text, label, field_def.get("type", "amount"))
            if value is not None:
                if field_def.get("type", "amount") == "amount" and isinstance(value, (int, float)):
                    value = value * unit_multiplier
                result[field_key] = {
                    "label": label,
                    "value": value,
                    "type": field_def.get("type", "amount"),
                    "source": "rule",
                }

        return result

    def _extract_field_value(
        self, text: str, field_label: str, value_type: str
    ) -> Optional[Any]:
        """
        从文本中提取指定字段的值

        支持多种报表格式：
        - "项目名称          金额"
        - "项目名称  xxx万元"
        - "项目名称：xxx"
        """
        escaped_label = re.escape(field_label)

        patterns = [
            rf"{escaped_label}\s*[：:]\s*([^\n，。；\s]+)",
            rf"{escaped_label}\s+([\d,，.]+\s*(?:万|亿|元)?)",
            rf"{escaped_label}\s+(?:[\d,，.]+\s*)?([\d,，.]+\s*(?:万|亿|元)?)",
        ]

        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                raw_value = match.group(1).strip()
                parsed = self._parse_amount(raw_value) if value_type == "amount" else raw_value
                if parsed is not None:
                    return parsed

        return None

    def _parse_amount(self, raw: str) -> Optional[float]:
        """
        解析金额字符串为数值

        支持格式：
        - "1,234.56万元" -> 12345600.0
        - "1.5亿" -> 150000000.0
        - "1234.56" -> 1234.56
        """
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

    def _llm_extract(
        self,
        text: str,
        statement_type: str,
        field_defs: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        基于LLM的字段提取

        当规则提取遗漏字段时，通过LLM补充提取。
        """
        fields = field_defs.get("fields", {})
        field_list = [f"{k}({v['label']})" for k, v in fields.items()]
        fields_desc = "、".join(field_list)

        statement_label = field_defs.get("label", statement_type)

        prompt = f"""请从以下财务报告文本中提取{statement_label}的关键字段值。

需要提取的字段：{fields_desc}

请以JSON格式输出，key为字段编码，value为数值（统一为元为单位，纯数字）。
如果某个字段在文本中未找到，对应value设为null。

仅输出JSON对象，不要输出其他内容。

财务报告文本：
{text[:4000]}"""

        try:
            response = self._llm_client.chat(prompt)
            return self._parse_llm_extract(response, fields)
        except Exception as e:
            logger.warning("LLM field extraction failed: %s", str(e))
            return {}

    def _parse_llm_extract(
        self, response: str, fields: Dict[str, Any]
    ) -> Dict[str, Any]:
        """解析LLM字段提取结果"""
        try:
            json_match = re.search(r"\{.*\}", response, re.DOTALL)
            if not json_match:
                return {}

            data = json.loads(json_match.group())
            result = {}

            for field_key, field_def in fields.items():
                if field_key in data and data[field_key] is not None:
                    value = data[field_key]
                    if isinstance(value, (int, float)):
                        result[field_key] = {
                            "label": field_def["label"],
                            "value": value,
                            "type": field_def.get("type", "amount"),
                            "source": "llm",
                        }

            return result
        except (json.JSONDecodeError, KeyError) as e:
            logger.warning("Failed to parse LLM extract response: %s", str(e))
            return {}

    def _merge_extract_results(
        self,
        rule_result: Dict[str, Any],
        llm_result: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        合并规则提取和LLM提取结果

        规则提取优先，LLM补充规则遗漏的字段。
        """
        merged = dict(rule_result)
        for key, value in llm_result.items():
            if key not in merged:
                merged[key] = value
        return merged

    def _calculate_completeness(
        self, extracted: Dict[str, Any], field_defs: Dict[str, Any]
    ) -> float:
        """计算字段提取完整度"""
        fields = field_defs.get("fields", {})
        if not fields:
            return 0.0

        required_fields = {k for k, v in fields.items() if v.get("required", False)}
        if not required_fields:
            return 1.0

        extracted_required = sum(1 for k in required_fields if k in extracted)
        return round(extracted_required / len(required_fields), 2)

    def _calculate_financial_ratios(
        self, statements: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        自动计算财务比率

        基于提取的原始数据计算偿债能力、盈利能力、运营能力指标。
        """
        ratios = {}
        ratio_defs = self._ontology.get_financial_ratios()

        bs_fields = statements.get("balance_sheet", {}).get("fields", {})
        is_fields = statements.get("income_statement", {}).get("fields", {})

        for category_key, category_def in ratio_defs.items():
            category_ratios = {}
            for ratio_key, ratio_def in category_def.get("ratios", {}).items():
                value = self._evaluate_ratio_formula(ratio_def["formula"], bs_fields, is_fields)
                if value is not None:
                    risk_level = self._evaluate_ratio_risk(ratio_key, value, ratio_def)
                    category_ratios[ratio_key] = {
                        "label": ratio_def["label"],
                        "value": round(value, 4),
                        "unit": ratio_def.get("unit", ""),
                        "formula": ratio_def["formula"],
                        "risk_level": risk_level,
                        "normal_range": ratio_def.get("normal_range", []),
                    }

            if category_ratios:
                ratios[category_key] = {
                    "label": category_def["label"],
                    "ratios": category_ratios,
                }

        return ratios

    def _evaluate_ratio_formula(
        self,
        formula: str,
        bs_fields: Dict[str, Any],
        is_fields: Dict[str, Any],
    ) -> Optional[float]:
        """
        计算财务比率公式

        将公式中的字段编码替换为实际值后计算。
        """
        all_fields = {}
        for k, v in bs_fields.items():
            if isinstance(v, dict) and "value" in v:
                all_fields[k] = v["value"]
        for k, v in is_fields.items():
            if isinstance(v, dict) and "value" in v:
                all_fields[k] = v["value"]

        tokens = re.findall(r"[a-z_]+", formula)
        eval_formula = formula
        for token in tokens:
            if token in all_fields:
                eval_formula = eval_formula.replace(token, str(all_fields[token]))
            else:
                return None

        try:
            result = eval(eval_formula)
            if isinstance(result, (int, float)) and not (result != result):
                return float(result)
            return None
        except Exception:
            return None

    def _evaluate_ratio_risk(
        self, ratio_key: str, value: float, ratio_def: Dict[str, Any]
    ) -> str:
        """评估财务比率的风险等级"""
        risk_levels = ratio_def.get("risk_level", {})
        warning = ratio_def.get("warning_threshold")

        if warning is not None:
            if ratio_key in ("asset_liability_ratio",):
                if value > warning:
                    return "high"
                return "normal"
            elif ratio_key in ("current_ratio", "quick_ratio"):
                if value < warning:
                    return "high"
                return "normal"
            elif ratio_key in ("gross_margin", "net_margin", "roe", "receivable_turnover"):
                if value < warning:
                    return "medium"
                return "normal"

        return "normal"

    def _detect_anomalies(
        self,
        statements: Dict[str, Any],
        ratios: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """
        检测异常财务指标

        基于行业基准值和逻辑一致性检查。
        """
        anomalies = []

        bs_fields = statements.get("balance_sheet", {}).get("fields", {})
        is_fields = statements.get("income_statement", {}).get("fields", {})

        total_assets = self._get_field_value(bs_fields, "total_assets")
        total_liabilities = self._get_field_value(bs_fields, "total_liabilities")
        total_equity = self._get_field_value(bs_fields, "total_equity")

        if total_assets is not None and total_liabilities is not None and total_equity is not None:
            if abs(total_assets - total_liabilities - total_equity) > total_assets * 0.05:
                anomalies.append({
                    "type": "consistency",
                    "level": "high",
                    "description": "资产总计不等于负债合计加所有者权益合计",
                    "detail": f"资产总计({total_assets}) != 负债合计({total_liabilities}) + 所有者权益({total_equity}) = {total_liabilities + total_equity}",
                })

        operating_revenue = self._get_field_value(is_fields, "operating_revenue")
        net_profit = self._get_field_value(is_fields, "net_profit")
        if operating_revenue is not None and net_profit is not None:
            if operating_revenue > 0 and net_profit > operating_revenue:
                anomalies.append({
                    "type": "logic",
                    "level": "high",
                    "description": "净利润超过营业收入，数据可能异常",
                    "detail": f"净利润({net_profit}) > 营业收入({operating_revenue})",
                })

        for category_key, category_data in ratios.items():
            for ratio_key, ratio_data in category_data.get("ratios", {}).items():
                if ratio_data.get("risk_level") in ("high", "medium"):
                    anomalies.append({
                        "type": "ratio_warning",
                        "level": ratio_data["risk_level"],
                        "description": f"{ratio_data['label']}异常",
                        "detail": f"{ratio_data['label']}为{ratio_data['value']}{ratio_data.get('unit', '')}，正常范围为{ratio_data.get('normal_range', [])}",
                    })

        return anomalies

    def _get_field_value(self, fields: Dict[str, Any], key: str) -> Optional[float]:
        """从字段字典中获取数值"""
        field = fields.get(key)
        if field and isinstance(field, dict) and "value" in field:
            val = field["value"]
            if isinstance(val, (int, float)):
                return float(val)
        return None

    def _generate_summary(
        self,
        statements: Dict[str, Any],
        ratios: Dict[str, Any],
        anomalies: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """生成财报解析摘要"""
        statement_summary = {}
        for st_type, st_data in statements.items():
            statement_summary[st_type] = {
                "label": st_data.get("label", st_type),
                "completeness": st_data.get("completeness", 0),
                "field_count": len(st_data.get("fields", {})),
            }

        ratio_summary = {}
        for cat_key, cat_data in ratios.items():
            ratio_summary[cat_key] = {
                "label": cat_data.get("label", cat_key),
                "ratio_count": len(cat_data.get("ratios", {})),
            }

        high_anomaly_count = sum(1 for a in anomalies if a.get("level") == "high")
        medium_anomaly_count = sum(1 for a in anomalies if a.get("level") == "medium")

        return {
            "statements": statement_summary,
            "ratios": ratio_summary,
            "anomaly_count": len(anomalies),
            "high_anomaly_count": high_anomaly_count,
            "medium_anomaly_count": medium_anomaly_count,
            "overall_assessment": "异常" if high_anomaly_count > 0 else ("关注" if medium_anomaly_count > 0 else "正常"),
        }
