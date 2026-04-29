"""
病历结构化引擎

基于"规则引擎 + LLM推理"双层架构，将非结构化病历文本转化为结构化数据。

核心设计理念：
1. 规则引擎先行：基于正则模式和关键词匹配进行确定性字段提取
2. LLM推理补充：对规则无法覆盖的复杂表述进行语义理解
3. 字段校验：基于医疗本体定义进行字段类型校验和必填项检查
4. 多类型支持：门诊病历/住院病历等不同类型的结构化

结构化流程：
1. 病历分类 -> 2. 段落识别 -> 3. 规则提取 -> 4. LLM补充提取 -> 5. 字段校验 -> 6. 结果汇总

验收标准：
- 核心字段提取F1值>85%
"""

import json
import re
import time
from typing import Any, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger


class MedicalRecordParser(SingletonService):
    """
    病历结构化引擎

    采用规则引擎+LLM推理双层架构：
    - 第一层：规则引擎基于正则模式和关键词匹配进行确定性字段提取
    - 第二层：LLM对规则无法覆盖的复杂表述进行语义理解

    结构化结果包含：
    - 结构化字段数据（按病历类型定义的字段体系）
    - 提取置信度（每个字段的提取置信度）
    - 缺失字段提示（必填但未提取到的字段）
    - 整体完整度评估
    """

    def initialize(self):
        from app.core.medical_ontology import MedicalOntology
        self._ontology = MedicalOntology()
        self._llm_client = None
        self._init_llm_client()
        logger.info("MedicalRecordParser initialized")

    def _init_llm_client(self) -> None:
        """初始化LLM客户端"""
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception as e:
            logger.warning("Failed to init LLM client for medical record parser: %s", str(e))
            self._llm_client = None

    def parse_record(
        self,
        text: str,
        record_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        对病历文本进行结构化

        Args:
            text: 病历文本
            record_type: 病历类型(outpatient/inpatient)，为None时自动分类

        Returns:
            结构化结果，包含字段数据、置信度、缺失字段、完整度评估
        """
        start_time = time.time()

        if not text or not text.strip():
            return {
                "status": "error",
                "error": "病历文本为空",
                "structured_data": {},
            }

        if record_type is None:
            record_type = self._ontology.classify_record_type(text)

        record_type_label = self._ontology.get_record_type_labels().get(record_type, "未知")
        record_fields = self._ontology.get_record_fields(record_type)

        if not record_fields:
            return {
                "status": "error",
                "error": f"不支持的病历类型: {record_type}",
                "structured_data": {},
            }

        rule_result = self._rule_based_extract(text, record_type, record_fields)

        llm_result = self._llm_extract(text, record_type, record_fields)

        merged_result = self._merge_results(rule_result, llm_result)

        missing_fields = self._check_missing_fields(merged_result, record_fields)

        completeness = self._calculate_completeness(merged_result, record_fields)

        result = {
            "status": "success",
            "record_type": record_type,
            "record_type_label": record_type_label,
            "structured_data": merged_result,
            "missing_fields": missing_fields,
            "completeness": completeness,
            "parse_time": round(time.time() - start_time, 3),
        }

        logger.info(
            "Medical record parsing completed: type=%s, completeness=%.1f%%",
            record_type, completeness["overall"] * 100,
        )
        return result

    def _rule_based_extract(
        self,
        text: str,
        record_type: str,
        record_fields: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        基于规则引擎提取病历字段

        Args:
            text: 病历文本
            record_type: 病历类型
            record_fields: 字段定义

        Returns:
            规则提取结果
        """
        result = {}

        for section_key, section_def in record_fields.get("sections", {}).items():
            section_data = {}
            section_label = section_def["label"]

            section_text = self._extract_section_text(text, section_label)

            for field_key, field_def in section_def.get("fields", {}).items():
                field_label = field_def["label"]
                field_type = field_def.get("type", "text")

                value = self._extract_field_value(
                    text, section_text, field_key, field_label, field_type
                )
                if value is not None:
                    section_data[field_key] = {
                        "value": value,
                        "source": "rule",
                        "confidence": 0.9,
                    }

            if section_data:
                result[section_key] = section_data

        return result

    def _extract_section_text(self, text: str, section_label: str) -> str:
        """
        提取病历中某个章节的文本

        Args:
            text: 完整病历文本
            section_label: 章节标签

        Returns:
            章节文本
        """
        pattern = rf'{section_label}[：:]\s*(.*?)(?=\n\s*\n|\n[^\s]{{2,}}[：:]|$)'
        match = re.search(pattern, text, re.DOTALL)
        if match:
            return match.group(1).strip()

        pattern2 = rf'{section_label}\s*\n(.*?)(?=\n\s*\n|\n[^\s]{{2,}}\s*\n|$)'
        match2 = re.search(pattern2, text, re.DOTALL)
        if match2:
            return match2.group(1).strip()

        pattern3 = rf'{section_label}[：:]?\s*(.+?)(?=\n)'
        match3 = re.search(pattern3, text)
        if match3:
            return match3.group(1).strip()

        return ""

    def _extract_field_value(
        self,
        full_text: str,
        section_text: str,
        field_key: str,
        field_label: str,
        field_type: str,
    ) -> Optional[str]:
        """
        提取单个字段值

        Args:
            full_text: 完整病历文本
            section_text: 章节文本
            field_key: 字段键名
            field_label: 字段标签
            field_type: 字段类型

        Returns:
            提取到的字段值
        """
        search_text = section_text if section_text else full_text

        extractors = {
            "patient_name": self._extract_patient_name,
            "gender": self._extract_gender,
            "age": self._extract_age,
            "visit_date": self._extract_date,
            "admission_date": self._extract_date,
            "discharge_date": self._extract_date,
            "chief_complaint": self._extract_chief_complaint,
            "primary_diagnosis": self._extract_primary_diagnosis,
            "body_temperature": self._extract_temperature,
            "pulse": self._extract_pulse,
            "blood_pressure": self._extract_blood_pressure,
            "respiratory_rate": self._extract_respiratory_rate,
            "allergy_history": self._extract_allergy_history,
            "attending_doctor": self._extract_doctor,
            "department": self._extract_department,
        }

        if field_key in extractors:
            value = extractors[field_key](search_text)
            if value is None and section_text:
                value = extractors[field_key](full_text)
            return value

        pattern = rf'{field_label}[：:]\s*(.+?)[\n\r,，。；;]'
        match = re.search(pattern, search_text)
        if match:
            return match.group(1).strip()

        return None

    def _extract_patient_name(self, text: str) -> Optional[str]:
        """提取患者姓名"""
        patterns = [
            r'(?:姓名|患者)[：:]\s*([\u4e00-\u9fff]{2,4})',
            r'患者([\u4e00-\u9fff]{2,4})(?:，|,|男|女)',
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(1).strip()
        return None

    def _extract_gender(self, text: str) -> Optional[str]:
        """提取性别"""
        patterns = [
            r'性别[：:]\s*(男|女)',
            r'([\u4e00-\u9fff]{2,4})[，,]\s*(男|女)',
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(match.lastindex).strip()
        if "男" in text[:50]:
            return "男"
        if "女" in text[:50]:
            return "女"
        return None

    def _extract_age(self, text: str) -> Optional[str]:
        """提取年龄"""
        patterns = [
            r'年龄[：:]\s*(\d+)\s*岁',
            r'(\d+)\s*岁',
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return f"{match.group(1)}岁"
        return None

    def _extract_date(self, text: str) -> Optional[str]:
        """提取日期"""
        patterns = [
            r'(\d{4}年\d{1,2}月\d{1,2}日)',
            r'(\d{4}[-/]\d{1,2}[-/]\d{1,2})',
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(1).strip()
        return None

    def _extract_chief_complaint(self, text: str) -> Optional[str]:
        """提取主诉"""
        patterns = [
            r'主诉[：:]\s*(.+?)(?:\n|。|现病史)',
            r'主诉[：:]\s*(.+?)(?:$)',
            r'主诉[：:]\s*(.+)',
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.DOTALL)
            if match:
                value = match.group(1).strip()
                if len(value) > 200:
                    value = value[:200]
                return value
        return None

    def _extract_primary_diagnosis(self, text: str) -> Optional[str]:
        """提取主要诊断"""
        patterns = [
            r'(?:主要诊断|诊断|初步诊断)[：:]\s*1[.、]\s*(.+?)(?:\s*2[.、]|(?:\n|。|;|；))',
            r'(?:主要诊断|诊断|初步诊断)[：:]\s*(.+?)(?:\n|。|;|；)',
            r'(?:主要诊断|诊断|初步诊断)[：:]\s*(.+)',
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(1).strip()
        return None

    def _extract_temperature(self, text: str) -> Optional[str]:
        """提取体温"""
        patterns = [
            r'(?:体温|T)[：:]\s*(\d+\.?\d*)\s*[°度]?C?',
            r'体温\s*(\d+\.?\d*)\s*[°度]?',
            r'T\s*(\d+\.?\d*)\s*[°度]?',
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                val = float(match.group(1))
                if 35 <= val <= 42:
                    return f"{match.group(1)}度"
        return None

    def _extract_pulse(self, text: str) -> Optional[str]:
        """提取脉搏"""
        patterns = [
            r'(?:脉搏|P|心率|HR)[：:]\s*(\d+)\s*次[/每]?分',
            r'脉搏\s*(\d+)\s*次[/每]?分',
            r'(?:P|HR)\s*(\d+)\s*次[/每]?分',
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return f"{match.group(1)}次/分"
        return None

    def _extract_blood_pressure(self, text: str) -> Optional[str]:
        """提取血压"""
        patterns = [
            r'(?:血压|BP)[：:]\s*(\d+/\d+)\s*mmHg',
            r'(?:血压|BP)[：:]\s*(\d+/\d+)',
            r'血压\s*(\d+/\d+)\s*mmHg',
            r'BP\s*(\d+/\d+)',
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return f"{match.group(1)}mmHg"
        return None

    def _extract_respiratory_rate(self, text: str) -> Optional[str]:
        """提取呼吸频率"""
        patterns = [
            r'(?:呼吸|R)[：:]\s*(\d+)\s*次[/每]?分',
            r'呼吸\s*(\d+)\s*次[/每]?分',
            r'R\s*(\d+)\s*次[/每]?分',
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return f"{match.group(1)}次/分"
        return None

    def _extract_allergy_history(self, text: str) -> Optional[str]:
        """提取过敏史"""
        patterns = [
            r'过敏史[：:]\s*(.+?)(?:\n|。|;|；)',
            r'(?:否认|无)(?:食物|药物)?过敏史',
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(0).strip()
        return None

    def _extract_doctor(self, text: str) -> Optional[str]:
        """提取接诊医师"""
        patterns = [
            r'(?:接诊医师|主治医师|住院医师|医师|医生)[：:]\s*([\u4e00-\u9fff]{2,4})',
            r'(?:诊断|处理).{0,50}?([\u4e00-\u9fff]{2,3})(?:医师|医生)',
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(1).strip()
        return None

    def _extract_department(self, text: str) -> Optional[str]:
        """提取科室"""
        patterns = [
            r'(?:科室|就诊科室|门诊科室)[：:]\s*([\u4e00-\u9fff]+)',
            r'([\u4e00-\u9fff]{2,6}(?:科|室|中心))',
        ]
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                return match.group(1).strip()
        return None

    def _llm_extract(
        self,
        text: str,
        record_type: str,
        record_fields: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        LLM补充提取病历字段

        Args:
            text: 病历文本
            record_type: 病历类型
            record_fields: 字段定义

        Returns:
            LLM提取结果
        """
        if not self._llm_client:
            return {}

        try:
            field_spec = {}
            for section_key, section_def in record_fields.get("sections", {}).items():
                section_fields = {}
                for field_key, field_def in section_def.get("fields", {}).items():
                    section_fields[field_key] = {
                        "label": field_def["label"],
                        "type": field_def.get("type", "text"),
                        "required": field_def.get("required", False),
                    }
                field_spec[section_key] = {
                    "label": section_def["label"],
                    "fields": section_fields,
                }

            prompt = f"""请从以下病历文本中提取结构化信息，病历类型为：{self._ontology.get_record_type_labels().get(record_type, "未知")}

病历内容：
{text[:3000]}

需要提取的字段定义：
{json.dumps(field_spec, ensure_ascii=False, indent=2)}

请以JSON格式返回提取结果，格式与字段定义一致。仅返回JSON，不要其他内容。如某字段无法提取，设为null。"""

            response = self._llm_client.generate(prompt)
            if not response:
                return {}

            llm_result = json.loads(response)
            cleaned = {}

            for section_key, section_data in llm_result.items():
                if isinstance(section_data, dict):
                    section_cleaned = {}
                    for field_key, value in section_data.items():
                        if value is not None:
                            section_cleaned[field_key] = {
                                "value": str(value),
                                "source": "llm",
                                "confidence": 0.7,
                            }
                    if section_cleaned:
                        cleaned[section_key] = section_cleaned

            return cleaned

        except Exception as e:
            logger.warning("LLM medical record extraction failed: %s", str(e))
            return {}

    def _merge_results(
        self,
        rule_result: Dict[str, Any],
        llm_result: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        合并规则提取和LLM提取结果

        规则提取结果优先级高于LLM提取结果

        Args:
            rule_result: 规则提取结果
            llm_result: LLM提取结果

        Returns:
            合并后的结果
        """
        merged = {}

        for section_key, section_data in rule_result.items():
            merged[section_key] = dict(section_data)

        for section_key, section_data in llm_result.items():
            if section_key not in merged:
                merged[section_key] = dict(section_data)
            else:
                for field_key, field_data in section_data.items():
                    if field_key not in merged[section_key]:
                        merged[section_key][field_key] = field_data

        return merged

    def _check_missing_fields(
        self,
        structured_data: Dict[str, Any],
        record_fields: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """
        检查缺失的必填字段

        Args:
            structured_data: 结构化数据
            record_fields: 字段定义

        Returns:
            缺失字段列表
        """
        missing = []

        for section_key, section_def in record_fields.get("sections", {}).items():
            for field_key, field_def in section_def.get("fields", {}).items():
                if field_def.get("required", False):
                    section_data = structured_data.get(section_key, {})
                    if field_key not in section_data or not section_data[field_key].get("value"):
                        missing.append({
                            "section": section_key,
                            "section_label": section_def["label"],
                            "field": field_key,
                            "field_label": field_def["label"],
                        })

        return missing

    def _calculate_completeness(
        self,
        structured_data: Dict[str, Any],
        record_fields: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        计算字段提取完整度

        Args:
            structured_data: 结构化数据
            record_fields: 字段定义

        Returns:
            完整度评估结果
        """
        total_fields = 0
        extracted_fields = 0
        required_total = 0
        required_extracted = 0
        section_details = {}

        for section_key, section_def in record_fields.get("sections", {}).items():
            section_total = 0
            section_extracted = 0
            section_data = structured_data.get(section_key, {})

            for field_key, field_def in section_def.get("fields", {}).items():
                section_total += 1
                total_fields += 1

                if field_key in section_data and section_data[field_key].get("value"):
                    section_extracted += 1
                    extracted_fields += 1

                if field_def.get("required", False):
                    required_total += 1
                    if field_key in section_data and section_data[field_key].get("value"):
                        required_extracted += 1

            section_details[section_key] = {
                "label": section_def["label"],
                "total": section_total,
                "extracted": section_extracted,
                "rate": round(section_extracted / section_total, 4) if section_total > 0 else 0,
            }

        overall = round(extracted_fields / total_fields, 4) if total_fields > 0 else 0
        required_rate = round(required_extracted / required_total, 4) if required_total > 0 else 0

        return {
            "overall": overall,
            "overall_label": f"{overall * 100:.1f}%",
            "total_fields": total_fields,
            "extracted_fields": extracted_fields,
            "required_total": required_total,
            "required_extracted": required_extracted,
            "required_rate": required_rate,
            "sections": section_details,
        }

    def get_record_types(self) -> Dict[str, str]:
        """获取支持的病历类型"""
        return self._ontology.get_record_type_labels()

    def get_record_fields(self, record_type: str) -> Dict[str, Any]:
        """获取病历字段定义"""
        return self._ontology.get_record_fields(record_type)
