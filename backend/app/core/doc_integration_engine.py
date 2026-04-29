"""
多文档信息整合引擎

实现多格式文档的批量导入、关键信息提取和统一报表整合，支持：
1. 多格式文档批量导入：支持PDF/Word/Excel/CSV/Markdown/TXT等5+格式
2. 关键字段自动提取：基于规则+LLM提取文档中的关键字段
3. 统一模板整合：按用户指定模板将多文档信息整理成统一报表
4. 跨格式信息对齐：不同格式文档中相同语义字段的自动对齐
5. 整合冲突检测：多文档间信息矛盾/冲突的自动检测

技术指标：
- 支持5+格式文档批量整合
- 关键字段提取率>90%
"""

import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger


class DocIntegrationEngine(SingletonService):
    """
    多文档信息整合引擎

    处理流程：
    1. 文档解析：调用DocumentProcessor解析各格式文档
    2. 字段提取：基于规则模板和LLM提取关键字段
    3. 字段对齐：将不同文档中的同义字段映射到统一字段名
    4. 冲突检测：检测多文档间的信息冲突
    5. 报表整合：按模板将提取的字段整合为统一报表
    """

    # 支持的文档格式
    SUPPORTED_FORMATS = {"pdf", "docx", "doc", "xlsx", "xls", "csv", "md", "txt"}

    # 内置字段提取模板
    FIELD_TEMPLATES = {
        "contract": {
            "name": "合同名称",
            "fields": [
                {"key": "contract_name", "label": "合同名称", "patterns": [
                    r"合同名称[：:]\s*(.+?)[\n\r]",
                    r"(.+?)合同",
                    r"协议名称[：:]\s*(.+?)[\n\r]",
                ]},
                {"key": "party_a", "label": "甲方", "patterns": [
                    r"甲方[（(]出租方[)）]?[：:]\s*(.+?)[\n\r,，]",
                    r"甲方[：:]\s*(.+?)[\n\r,，]",
                    r"买方[：:]\s*(.+?)[\n\r,，]",
                ]},
                {"key": "party_b", "label": "乙方", "patterns": [
                    r"乙方[（(]承租方[)）]?[：:]\s*(.+?)[\n\r,，]",
                    r"乙方[：:]\s*(.+?)[\n\r,，]",
                    r"卖方[：:]\s*(.+?)[\n\r,，]",
                ]},
                {"key": "contract_amount", "label": "合同金额", "patterns": [
                    r"合同金额[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                    r"总金额[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                    r"总价[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                    r"金额[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                ]},
                {"key": "sign_date", "label": "签订日期", "patterns": [
                    r"签订日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                    r"签署日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                    r"签约日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                ]},
                {"key": "expiry_date", "label": "到期日期", "patterns": [
                    r"到期日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                    r"有效期至[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                    r"截止日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                ]},
            ],
        },
        "quotation": {
            "name": "报价单",
            "fields": [
                {"key": "supplier", "label": "供应商", "patterns": [
                    r"供应商[：:]\s*(.+?)[\n\r,，]",
                    r"报价方[：:]\s*(.+?)[\n\r,，]",
                    r"卖方[：:]\s*(.+?)[\n\r,，]",
                ]},
                {"key": "product_name", "label": "产品名称", "patterns": [
                    r"产品名称[：:]\s*(.+?)[\n\r,，]",
                    r"商品名称[：:]\s*(.+?)[\n\r,，]",
                    r"品名[：:]\s*(.+?)[\n\r,，]",
                ]},
                {"key": "unit_price", "label": "单价", "patterns": [
                    r"单价[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?[/每]",
                    r"价格[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?[/每]",
                ]},
                {"key": "total_price", "label": "总价", "patterns": [
                    r"总价[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                    r"合计金额[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                    r"总计[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                ]},
                {"key": "quantity", "label": "数量", "patterns": [
                    r"数量[：:]\s*([\d,，.]+)\s*[台件个套批]?",
                    r"订购数量[：:]\s*([\d,，.]+)",
                ]},
                {"key": "delivery_date", "label": "交货日期", "patterns": [
                    r"交货日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                    r"交付日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                    r"预计到货[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                ]},
                {"key": "validity", "label": "报价有效期", "patterns": [
                    r"报价有效期[：:]\s*(\d+)[天日]",
                    r"有效期[：:]\s*(\d+)[天日]",
                ]},
            ],
        },
        "invoice": {
            "name": "发票",
            "fields": [
                {"key": "invoice_number", "label": "发票号码", "patterns": [
                    r"发票号码[：:]\s*(\d+)",
                    r"发票代码[：:]\s*(\d+)",
                    r"No[.：:]\s*(\d+)",
                ]},
                {"key": "invoice_date", "label": "开票日期", "patterns": [
                    r"开票日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                    r"发票日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                ]},
                {"key": "seller", "label": "销方名称", "patterns": [
                    r"销方名称[：:]\s*(.+?)[\n\r,，]",
                    r"销售方[：:]\s*(.+?)[\n\r,，]",
                    r"卖方[：:]\s*(.+?)[\n\r,，]",
                ]},
                {"key": "buyer", "label": "购方名称", "patterns": [
                    r"购方名称[：:]\s*(.+?)[\n\r,，]",
                    r"购买方[：:]\s*(.+?)[\n\r,，]",
                    r"买方[：:]\s*(.+?)[\n\r,，]",
                ]},
                {"key": "amount", "label": "金额", "patterns": [
                    r"金额[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                    r"合计金额[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                ]},
                {"key": "tax_amount", "label": "税额", "patterns": [
                    r"税额[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                    r"增值税额[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                ]},
            ],
        },
        "report": {
            "name": "报告",
            "fields": [
                {"key": "report_title", "label": "报告标题", "patterns": [
                    r"报告标题[：:]\s*(.+?)[\n\r]",
                    r"(.+?)报告",
                ]},
                {"key": "author", "label": "作者", "patterns": [
                    r"作者[：:]\s*(.+?)[\n\r,，]",
                    r"编写人[：:]\s*(.+?)[\n\r,，]",
                    r"负责人[：:]\s*(.+?)[\n\r,，]",
                ]},
                {"key": "report_date", "label": "报告日期", "patterns": [
                    r"报告日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                    r"编制日期[：:]\s*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)",
                ]},
                {"key": "summary", "label": "摘要", "patterns": [
                    r"摘\s*要[：:]\s*(.+?)(?=[\n\r]{2,}|关键词|关键字)",
                    r"概\s*述[：:]\s*(.+?)(?=[\n\r]{2,}|关键词|关键字)",
                ]},
            ],
        },
        "logistics": {
            "name": "物流单据",
            "fields": [
                {"key": "tracking_number", "label": "运单号", "patterns": [
                    r"运单号[：:]\s*(\w+)",
                    r"快递单号[：:]\s*(\w+)",
                    r"物流单号[：:]\s*(\w+)",
                ]},
                {"key": "sender", "label": "寄件人", "patterns": [
                    r"寄件人[：:]\s*(.+?)[\n\r,，]",
                    r"发件人[：:]\s*(.+?)[\n\r,，]",
                ]},
                {"key": "receiver", "label": "收件人", "patterns": [
                    r"收件人[：:]\s*(.+?)[\n\r,，]",
                    r"收货人[：:]\s*(.+?)[\n\r,，]",
                ]},
                {"key": "weight", "label": "重量", "patterns": [
                    r"重量[：:]\s*([\d.]+)\s*[kK][gG]?",
                    r"毛重[：:]\s*([\d.]+)\s*[kK][gG]?",
                ]},
                {"key": "shipping_fee", "label": "运费", "patterns": [
                    r"运费[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                    r"快递费[：:]\s*(?:人民币|RMB|￥)?\s*([\d,，.]+)\s*万?元?",
                ]},
            ],
        },
    }

    # 字段同义词映射表，用于跨文档字段对齐
    FIELD_SYNONYMS = {
        "supplier": ["供应商", "报价方", "卖方", "销方", "供方", "供货方"],
        "buyer": ["买方", "购方", "采购方", "购买方", "需方"],
        "amount": ["金额", "总价", "合计金额", "总计", "合同金额", "总金额"],
        "date": ["日期", "签订日期", "签署日期", "开票日期", "报告日期", "交货日期"],
        "quantity": ["数量", "订购数量", "采购数量", "数量"],
    }

    def initialize(self):
        self._llm_client = None
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception:
            logger.warning("LLMClient not available, rule-based extraction only")
        logger.info("DocIntegrationEngine initialized, supported formats: %s", ", ".join(self.SUPPORTED_FORMATS))

    def extract_fields(
        self,
        text: str,
        template_type: Optional[str] = None,
        custom_fields: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """
        从文本中提取关键字段

        Args:
            text: 文档文本内容
            template_type: 字段模板类型(contract/quotation/invoice/report/logistics)
            custom_fields: 自定义字段定义列表，格式同FIELD_TEMPLATES中的fields

        Returns:
            提取结果，包含提取的字段、模板类型、提取率等
        """
        start_time = time.time()

        if template_type and template_type in self.FIELD_TEMPLATES:
            fields = self.FIELD_TEMPLATES[template_type]["fields"]
        elif custom_fields:
            fields = custom_fields
            template_type = "custom"
        else:
            template_type = self._detect_template_type(text)
            fields = self.FIELD_TEMPLATES.get(template_type, {}).get("fields", [])

        extracted = {}
        for field_def in fields:
            key = field_def["key"]
            value = self._extract_field_value(text, field_def["patterns"])
            extracted[key] = {
                "label": field_def["label"],
                "value": value,
                "source": "rule" if value else "not_found",
            }

        if self._llm_client and not all(v["value"] for v in extracted.values()):
            llm_extracted = self._llm_extract_fields(text, fields, extracted)
            for key, value in llm_extracted.items():
                if key in extracted and not extracted[key]["value"]:
                    extracted[key] = value

        total_fields = len(fields)
        found_fields = sum(1 for v in extracted.values() if v["value"])
        extraction_rate = found_fields / total_fields if total_fields > 0 else 0

        result = {
            "template_type": template_type,
            "template_name": self.FIELD_TEMPLATES.get(template_type, {}).get("name", "自定义"),
            "fields": extracted,
            "extraction_rate": round(extraction_rate, 4),
            "total_fields": total_fields,
            "found_fields": found_fields,
            "processing_time": round(time.time() - start_time, 3),
        }

        logger.info(
            "Field extraction completed: template=%s, rate=%.2f%%, fields=%d/%d",
            template_type, extraction_rate * 100, found_fields, total_fields,
        )
        return result

    def integrate_documents(
        self,
        documents: List[Dict[str, Any]],
        template_type: Optional[str] = None,
        output_template: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """
        批量整合多文档信息

        Args:
            documents: 文档列表，每个文档包含{text, filename, file_type}等
            template_type: 统一使用的字段模板类型
            output_template: 自定义输出模板，定义整合后的输出字段

        Returns:
            整合结果，包含统一报表、冲突列表、统计摘要
        """
        start_time = time.time()

        if not documents:
            return {
                "status": "error",
                "error": "文档列表为空",
                "report": {},
                "conflicts": [],
            }

        all_extractions = []
        for doc in documents:
            text = doc.get("text", "")
            filename = doc.get("filename", "unknown")
            file_type = doc.get("file_type", "unknown")

            if not text.strip():
                all_extractions.append({
                    "filename": filename,
                    "file_type": file_type,
                    "extraction": {},
                    "extraction_rate": 0,
                    "status": "empty",
                })
                continue

            doc_template = template_type or doc.get("template_type")
            extraction = self.extract_fields(text, template_type=doc_template)
            all_extractions.append({
                "filename": filename,
                "file_type": file_type,
                "extraction": extraction,
                "extraction_rate": extraction["extraction_rate"],
                "status": "success",
            })

        conflicts = self._detect_conflicts(all_extractions)

        report = self._generate_report(all_extractions, output_template)

        total_docs = len(documents)
        success_docs = sum(1 for e in all_extractions if e["status"] == "success")
        avg_rate = (
            sum(e["extraction_rate"] for e in all_extractions if e["status"] == "success")
            / success_docs
            if success_docs > 0
            else 0
        )

        result = {
            "status": "success",
            "report": report,
            "extractions": all_extractions,
            "conflicts": conflicts,
            "summary": {
                "total_documents": total_docs,
                "success_documents": success_docs,
                "failed_documents": total_docs - success_docs,
                "avg_extraction_rate": round(avg_rate, 4),
                "conflict_count": len(conflicts),
                "processing_time": round(time.time() - start_time, 3),
            },
        }

        logger.info(
            "Document integration completed: %d/%d docs, avg_rate=%.2f%%, conflicts=%d",
            success_docs, total_docs, avg_rate * 100, len(conflicts),
        )
        return result

    def compare_documents(
        self,
        documents: List[Dict[str, Any]],
        compare_fields: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        多文档字段对比分析

        Args:
            documents: 文档列表
            compare_fields: 需要对比的字段列表，为None时对比所有共有字段

        Returns:
            对比结果，包含字段对比矩阵、差异分析、推荐选择
        """
        all_extractions = []
        for doc in documents:
            text = doc.get("text", "")
            filename = doc.get("filename", "unknown")
            template_type = doc.get("template_type")
            extraction = self.extract_fields(text, template_type=template_type)
            all_extractions.append({
                "filename": filename,
                "fields": extraction["fields"],
            })

        common_fields = self._find_common_fields(all_extractions)
        if compare_fields:
            common_fields = [f for f in common_fields if f in compare_fields]

        comparison_matrix = {}
        for field_key in common_fields:
            values = {}
            for ext in all_extractions:
                field_data = ext["fields"].get(field_key, {})
                values[ext["filename"]] = field_data.get("value", None)
            comparison_matrix[field_key] = values

        differences = self._analyze_differences(comparison_matrix, all_extractions)

        recommendations = self._generate_recommendations(comparison_matrix, differences)

        return {
            "comparison_matrix": comparison_matrix,
            "common_fields": common_fields,
            "differences": differences,
            "recommendations": recommendations,
            "document_count": len(documents),
        }

    def get_template_types(self) -> List[Dict[str, str]]:
        """获取所有可用的字段模板类型"""
        return [
            {"key": key, "name": tmpl["name"]}
            for key, tmpl in self.FIELD_TEMPLATES.items()
        ]

    def get_template_fields(self, template_type: str) -> List[Dict[str, str]]:
        """获取指定模板的字段定义"""
        tmpl = self.FIELD_TEMPLATES.get(template_type)
        if not tmpl:
            return []
        return [{"key": f["key"], "label": f["label"]} for f in tmpl["fields"]]

    def _detect_template_type(self, text: str) -> str:
        """基于文本内容自动检测文档模板类型"""
        type_keywords = {
            "contract": ["合同", "协议", "甲方", "乙方", "签订", "违约", "条款"],
            "quotation": ["报价", "单价", "供应商", "总价", "报价有效期", "品名"],
            "invoice": ["发票", "发票号码", "税额", "销方", "购方", "开票日期"],
            "report": ["报告", "摘要", "关键词", "作者", "编制日期", "概述"],
            "logistics": ["运单", "快递", "物流", "寄件人", "收件人", "运费"],
        }

        scores = {}
        for doc_type, keywords in type_keywords.items():
            score = sum(1 for kw in keywords if kw in text)
            scores[doc_type] = score

        if not scores or max(scores.values()) == 0:
            return "contract"

        return max(scores, key=scores.get)

    def _extract_field_value(self, text: str, patterns: List[str]) -> Optional[str]:
        """使用正则模式提取字段值"""
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                value = match.group(1).strip() if match.groups() else match.group(0).strip()
                value = re.sub(r"[\s　]+", " ", value)
                if value:
                    return value
        return None

    def _llm_extract_fields(
        self,
        text: str,
        fields: List[Dict],
        existing: Dict[str, Dict],
    ) -> Dict[str, Dict]:
        """使用LLM补充提取未找到的字段"""
        missing_fields = [
            {"key": f["key"], "label": f["label"]}
            for f in fields
            if not existing.get(f["key"], {}).get("value")
        ]

        if not missing_fields or not self._llm_client:
            return {}

        field_desc = "\n".join(f'- {f["key"]}: {f["label"]}' for f in missing_fields)

        prompt = f"""请从以下文本中提取指定字段的值。如果文本中未包含某字段，则返回null。

需要提取的字段：
{field_desc}

文本内容：
{text[:3000]}

请以JSON格式返回，例如：{{"field_key": "提取的值"}}
仅返回JSON，不要其他内容。"""

        try:
            response = self._llm_client.generate(prompt, max_tokens=500)
            import json
            result = json.loads(response.strip())
            extracted = {}
            for f in missing_fields:
                key = f["key"]
                if key in result and result[key]:
                    extracted[key] = {
                        "label": f["label"],
                        "value": str(result[key]),
                        "source": "llm",
                    }
            return extracted
        except Exception as e:
            logger.warning("LLM field extraction failed: %s", str(e))
            return {}

    def _detect_conflicts(self, extractions: List[Dict]) -> List[Dict]:
        """
        检测多文档间的信息冲突

        当多个文档对同一字段给出不同值时，标记为冲突
        """
        conflicts = []
        field_values = {}

        for ext in extractions:
            if ext["status"] != "success":
                continue
            fields = ext["extraction"].get("fields", {})
            filename = ext["filename"]
            for key, field_data in fields.items():
                value = field_data.get("value")
                if value:
                    if key not in field_values:
                        field_values[key] = {}
                    field_values[key][filename] = value

        for key, values in field_values.items():
            unique_values = set(values.values())
            if len(unique_values) > 1:
                label = next(
                    (ext["extraction"]["fields"].get(key, {}).get("label", key))
                    for ext in extractions
                    if ext["status"] == "success"
                )
                conflicts.append({
                    "field_key": key,
                    "field_label": label,
                    "conflict_type": "value_mismatch",
                    "values": values,
                    "description": f"字段[{label}]在不同文档中存在不一致的值",
                })

        return conflicts

    def _generate_report(
        self,
        extractions: List[Dict],
        output_template: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """生成统一整合报表"""
        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "document_count": len(extractions),
            "data": {},
        }

        for ext in extractions:
            if ext["status"] != "success":
                continue
            filename = ext["filename"]
            fields = ext["extraction"].get("fields", {})
            doc_data = {}
            for key, field_data in fields.items():
                if field_data.get("value"):
                    doc_data[key] = {
                        "label": field_data["label"],
                        "value": field_data["value"],
                    }
            report["data"][filename] = doc_data

        if output_template:
            aligned_data = self._align_to_template(report["data"], output_template)
            report["aligned_data"] = aligned_data

        return report

    def _align_to_template(
        self,
        data: Dict[str, Dict],
        template: Dict,
    ) -> Dict[str, Any]:
        """将提取的数据对齐到输出模板"""
        aligned = {}
        template_fields = template.get("fields", [])

        for field_def in template_fields:
            target_key = field_def.get("key", "")
            target_label = field_def.get("label", "")
            source_keys = field_def.get("source_keys", [target_key])

            for doc_name, doc_data in data.items():
                for src_key in source_keys:
                    if src_key in doc_data:
                        if target_key not in aligned:
                            aligned[target_key] = {
                                "label": target_label,
                                "values": {},
                            }
                        aligned[target_key]["values"][doc_name] = doc_data[src_key]["value"]
                        break

        return aligned

    def _find_common_fields(self, extractions: List[Dict]) -> List[str]:
        """找出多个文档共有的字段"""
        if not extractions:
            return []

        field_sets = []
        for ext in extractions:
            field_keys = set(ext["fields"].keys())
            field_sets.append(field_keys)

        common = field_sets[0]
        for fs in field_sets[1:]:
            common = common & fs

        return sorted(list(common))

    def _analyze_differences(
        self,
        matrix: Dict[str, Dict],
        extractions: List[Dict],
    ) -> List[Dict]:
        """分析字段值差异"""
        differences = []

        for field_key, values in matrix.items():
            non_none_values = {k: v for k, v in values.items() if v is not None}
            if len(non_none_values) <= 1:
                continue

            unique_values = set(non_none_values.values())
            if len(unique_values) > 1:
                label = ""
                for ext in extractions:
                    if field_key in ext["fields"]:
                        label = ext["fields"][field_key].get("label", field_key)
                        break

                diff = {
                    "field_key": field_key,
                    "field_label": label,
                    "type": "value_difference",
                    "values": non_none_values,
                    "unique_count": len(unique_values),
                }

                if self._is_numeric_difference(non_none_values):
                    diff["type"] = "numeric_difference"
                    numeric_vals = {}
                    for k, v in non_none_values.items():
                        try:
                            numeric_vals[k] = float(re.sub(r"[,，]", "", v))
                        except ValueError:
                            pass
                    if numeric_vals:
                        diff["numeric_values"] = numeric_vals
                        diff["min_value"] = min(numeric_vals.values())
                        diff["max_value"] = max(numeric_vals.values())
                        diff["range"] = diff["max_value"] - diff["min_value"]

                differences.append(diff)

        return differences

    def _is_numeric_difference(self, values: Dict[str, str]) -> bool:
        """判断字段值差异是否为数值型差异"""
        numeric_count = 0
        for v in values.values():
            try:
                float(re.sub(r"[,，]", "", v))
                numeric_count += 1
            except ValueError:
                pass
        return numeric_count >= 2

    def _generate_recommendations(
        self,
        matrix: Dict[str, Dict],
        differences: List[Dict],
    ) -> List[Dict]:
        """基于对比分析生成推荐建议"""
        recommendations = []

        for diff in differences:
            if diff["type"] == "numeric_difference":
                numeric_vals = diff.get("numeric_values", {})
                if numeric_vals:
                    min_doc = min(numeric_vals, key=numeric_vals.get)
                    recommendations.append({
                        "field_key": diff["field_key"],
                        "field_label": diff["field_label"],
                        "recommendation": "lowest_price",
                        "recommended_source": min_doc,
                        "reason": f"在{diff['field_label']}方面，{min_doc}提供最低价格{numeric_vals[min_doc]}",
                    })

            elif diff["type"] == "value_difference":
                recommendations.append({
                    "field_key": diff["field_key"],
                    "field_label": diff["field_label"],
                    "recommendation": "manual_review",
                    "reason": f"在{diff['field_label']}方面存在差异，建议人工审核确认",
                })

        return recommendations
