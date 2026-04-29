"""
政策文件解读引擎

基于"规则引擎 + LLM推理"双层架构，对政策文件进行智能解读，
提取申报条件、支持内容、申报流程、申报材料等关键要素。

核心设计理念：
1. 规则引擎先行：基于政策要素模板和正则模式进行确定性要素提取
2. LLM推理补充：对规则无法覆盖的复杂政策表述进行语义理解
3. 要素结构化：将非结构化政策文本转化为结构化申报指南
4. 企业匹配：基于提取的申报条件进行企业适配度评估

解读流程：
1. 政策分类 -> 2. 申报条件提取 -> 3. 支持内容提取 -> 4. 流程材料提取 -> 5. LLM补充提取 -> 6. 结果汇总

验收标准：
- 申报条件提取准确率>85%
"""

import json
import re
import time
from typing import Any, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger


class PolicyInterpreterter(SingletonService):
    """
    政策文件解读引擎

    采用规则引擎+LLM推理双层架构：
    - 第一层：规则引擎基于政策要素模板和正则模式进行确定性要素提取
    - 第二层：LLM对规则无法覆盖的复杂政策表述进行语义理解

    解读结果包含：
    - 申报条件（主体类型/注册要求/经营年限/行业要求等）
    - 支持内容（支持方式/金额/期限等）
    - 申报流程（申报方式/平台/步骤/审核流程等）
    - 申报材料（必备材料/可选材料/格式要求等）
    - 联系方式（主管部门/联系人/电话等）
    """

    def initialize(self):
        from app.core.gov_ontology import GovOntology
        self._ontology = GovOntology()
        self._llm_client = None
        self._init_llm_client()
        logger.info("PolicyInterpreterter initialized")

    def _init_llm_client(self) -> None:
        """初始化LLM客户端"""
        try:
            from app.core.llm_client import LLMClient
            self._llm_client = LLMClient.get_instance()
        except Exception as e:
            logger.warning("Failed to init LLM client for policy interpreter: %s", str(e))
            self._llm_client = None

    def interpret_policy(
        self,
        text: str,
        policy_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        对政策文件进行智能解读

        Args:
            text: 政策文件文本
            policy_type: 政策类型(subsidy/tax/qualification/funding/talent)，为None时自动分类

        Returns:
            解读结果，包含申报条件、支持内容、申报流程、申报材料、联系方式
        """
        start_time = time.time()

        if not text or not text.strip():
            return {
                "status": "error",
                "error": "政策文件文本为空",
                "elements": {},
            }

        if policy_type is None:
            policy_type = self._classify_policy_type(text)

        conditions = self._extract_conditions(text)
        support = self._extract_support_content(text)
        process = self._extract_process(text)
        materials = self._extract_materials(text)
        contact = self._extract_contact_info(text)

        rule_elements = {
            "declaration_conditions": conditions,
            "support_content": support,
            "declaration_process": process,
            "declaration_materials": materials,
            "contact_info": contact,
        }

        llm_elements = self._llm_extract_elements(text, policy_type)
        if llm_elements:
            for key, value in llm_elements.items():
                if key in rule_elements and rule_elements[key]:
                    if isinstance(rule_elements[key], dict) and isinstance(value, dict):
                        for k, v in value.items():
                            if k not in rule_elements[key] or not rule_elements[key][k]:
                                rule_elements[key][k] = v
                elif key in rule_elements and not rule_elements[key]:
                    rule_elements[key] = value

        completeness = self._calculate_completeness(rule_elements)

        result = {
            "status": "success",
            "policy_type": policy_type,
            "policy_type_label": self._get_policy_type_label(policy_type),
            "elements": rule_elements,
            "completeness": completeness,
            "interpretation_time": round(time.time() - start_time, 3),
        }

        logger.info(
            "Policy interpretation completed: type=%s, completeness=%.1f%%",
            policy_type, completeness["overall"] * 100,
        )
        return result

    def _classify_policy_type(self, text: str) -> str:
        """
        自动分类政策类型

        Args:
            text: 政策文本

        Returns:
            政策类型
        """
        type_keywords = {
            "subsidy": ["补贴", "补助", "资助", "奖励", "扶持资金", "专项资金"],
            "tax": ["税收", "减免", "优惠", "退税", "免税", "抵扣", "加计扣除"],
            "qualification": ["认定", "资质", "认证", "评审", "评估", "等级"],
            "funding": ["基金", "融资", "贷款", "贴息", "担保", "投资"],
            "talent": ["人才", "引进", "培养", "安居", "落户", "住房补贴"],
        }

        best_type = "subsidy"
        best_score = 0

        for p_type, keywords in type_keywords.items():
            score = sum(1 for kw in keywords if kw in text)
            if score > best_score:
                best_score = score
                best_type = p_type

        return best_type

    def _get_policy_type_label(self, policy_type: str) -> str:
        """获取政策类型标签"""
        labels = {
            "subsidy": "补贴资助类",
            "tax": "税收优惠类",
            "qualification": "资质认定类",
            "funding": "融资支持类",
            "talent": "人才政策类",
        }
        return labels.get(policy_type, "其他")

    def _extract_conditions(self, text: str) -> Dict[str, Any]:
        """
        基于规则提取申报条件

        Args:
            text: 政策文本

        Returns:
            申报条件字典
        """
        conditions = {}

        entity_type_patterns = [
            r'(?:申报|申请|享受)主体[为是：:]\s*(.+?)[\n\r，。；]',
            r'(?:适用于|面向|支持对象)[：:]\s*(.+?)[\n\r，。；]',
            r'符合以下条件.{0,10}(?:企业|单位|机构|组织|个人)',
            r'(?:企业|单位|机构|个人).{0,5}(?:应当|须|应|需|必须).{0,20}(?:符合|满足|具备)',
        ]
        for pattern in entity_type_patterns:
            match = re.search(pattern, text)
            if match:
                conditions["entity_type"] = match.group(1).strip() if match.lastindex else match.group(0).strip()
                break

        registration_patterns = [
            r'(?:在|于).{0,5}(?:本[市区县省]|行政区域|辖区内).{0,5}(?:注册|登记|依法设立)',
            r'(?:注册|登记|设立).{0,5}(?:在|于).{0,5}(?:本[市区县省]|行政区域)',
            r'(?:依法|合法).{0,5}(?:注册|登记|设立).{0,10}(?:企业|单位|机构)',
        ]
        for pattern in registration_patterns:
            match = re.search(pattern, text)
            if match:
                conditions["registration_requirement"] = match.group(0).strip()
                break

        years_patterns = [
            r'(?:成立|注册|经营).{0,5}(\d+).{0,2}(?:年|年以上)',
            r'(?:满|超过|不低于).{0,3}(\d+).{0,2}年',
        ]
        for pattern in years_patterns:
            match = re.search(pattern, text)
            if match:
                conditions["operating_years"] = match.group(0).strip()
                break

        industry_patterns = [
            r'(?:属于|从事|涉及).{0,5}([\u4e00-\u9fff、]+(?:行业|产业|领域))',
            r'(?:重点|优先).{0,5}(?:支持|扶持|鼓励).{0,5}([\u4e00-\u9fff、]+(?:行业|产业|领域))',
        ]
        for pattern in industry_patterns:
            match = re.search(pattern, text)
            if match:
                conditions["industry_requirement"] = match.group(1).strip()
                break

        cert_patterns = [
            r'(?:具有|持有|获得|取得).{0,5}([\u4e00-\u9fff]+(?:资质|认证|认定|证书|许可证))',
            r'(?:高新技术企业|专精特新|科技型中小企业|瞪羚企业|独角兽)',
        ]
        for pattern in cert_patterns:
            match = re.search(pattern, text)
            if match:
                conditions["certification_requirement"] = match.group(0).strip()
                break

        revenue_patterns = [
            r'(?:年|年度).{0,5}(?:营业收入|营收|销售收入|主营业务收入).{0,5}(?:达到|不低于|超过|不少于).{0,5}([\d,，.]+\s*(?:万|亿)?元)',
            r'(?:营业收入|营收|销售收入).{0,10}(\d[\d,，.]*\s*(?:万|亿)?元)',
        ]
        for pattern in revenue_patterns:
            match = re.search(pattern, text)
            if match:
                conditions["revenue_requirement"] = match.group(0).strip()
                break

        return conditions

    def _extract_support_content(self, text: str) -> Dict[str, Any]:
        """
        基于规则提取支持内容

        Args:
            text: 政策文本

        Returns:
            支持内容字典
        """
        support = {}

        type_patterns = [
            r'(?:给予|提供|安排).{0,5}([\u4e00-\u9fff]+(?:补贴|补助|资助|奖励|扶持|贴息|担保))',
            r'(?:支持方式|扶持方式|资助方式)[：:]\s*(.+?)[\n\r，。；]',
            r'(?:资金|财政).{0,5}(?:支持|扶持|补助|补贴|奖励)',
        ]
        for pattern in type_patterns:
            match = re.search(pattern, text)
            if match:
                support["support_type"] = match.group(1).strip() if match.lastindex and match.lastindex >= 1 else match.group(0).strip()
                break

        amount_patterns = [
            r'(?:补贴|补助|资助|奖励|扶持).{0,10}(?:金额|额度|标准)[：:]\s*(.+?)[\n\r，。；]',
            r'(?:给予|提供).{0,5}(?:不超过|最高|最多).{0,5}([\d,，.]+\s*(?:万|亿)?元)',
            r'(?:按|按照).{0,5}([\d,，.]+%?).{0,5}(?:比例|标准).{0,5}(?:给予|补贴|补助)',
            r'(\d[\d,，.]*\s*(?:万|亿)?元).{0,5}(?:以内|以下|不超过|最高)',
            r'(?:不超过|最高|最多).{0,5}(\d[\d,，.]*\s*(?:万|亿)?元)',
        ]
        for pattern in amount_patterns:
            match = re.search(pattern, text)
            if match:
                support["support_amount"] = match.group(0).strip()
                break

        duration_patterns = [
            r'(?:支持|扶持|补贴|补助).{0,5}(?:期限|周期|年限)[：:]\s*(.+?)[\n\r，。；]',
            r'(?:连续|累计).{0,5}(\d+).{0,2}(?:年|个月)',
        ]
        for pattern in duration_patterns:
            match = re.search(pattern, text)
            if match:
                support["support_duration"] = match.group(0).strip()
                break

        quota_patterns = [
            r'(?:名额|指标|数量|名额限制)[：:]\s*(.+?)[\n\r，。；]',
            r'(?:不超过|最多|限额).{0,5}(\d+).{0,5}(?:家|个|项|名)',
        ]
        for pattern in quota_patterns:
            match = re.search(pattern, text)
            if match:
                support["support_quota"] = match.group(0).strip()
                break

        return support

    def _extract_process(self, text: str) -> Dict[str, Any]:
        """
        基于规则提取申报流程

        Args:
            text: 政策文本

        Returns:
            申报流程字典
        """
        process = {}

        method_patterns = [
            r'(?:申报|申请).{0,5}(?:方式|途径)[：:]\s*(.+?)[\n\r，。；]',
            r'(?:网上|线上|线下|现场).{0,5}(?:申报|申请|办理)',
            r'(?:通过|登录).{0,5}(?:网上|线上|系统|平台).{0,5}(?:申报|申请)',
        ]
        for pattern in method_patterns:
            match = re.search(pattern, text)
            if match:
                process["declaration_method"] = match.group(0).strip()
                break

        platform_patterns = [
            r'(?:登录|访问|进入).{0,5}(.{2,30}(?:平台|系统|网站|门户|网))',
            r'(?:网上|线上).{0,5}(?:申报|申请).{0,5}(?:平台|系统|网站)[：:]\s*(.+?)[\n\r，。；]',
        ]
        for pattern in platform_patterns:
            match = re.search(pattern, text)
            if match:
                process["declaration_platform"] = match.group(1).strip() if match.lastindex else match.group(0).strip()
                break

        steps = []
        step_patterns = [
            r'(?:第一步|步骤一|1[.、])\s*(.+?)[\n\r]',
            r'(?:第二步|步骤二|2[.、])\s*(.+?)[\n\r]',
            r'(?:第三步|步骤三|3[.、])\s*(.+?)[\n\r]',
        ]
        for pattern in step_patterns:
            matches = re.findall(pattern, text)
            steps.extend([m.strip() for m in matches])
        if steps:
            process["declaration_steps"] = steps

        review_patterns = [
            r'(?:审核|审批|审查).{0,5}(?:流程|程序|环节)[：:]\s*(.+?)[\n\r，。；]',
            r'(?:初审|复审|终审|专家评审|部门审核)',
        ]
        for pattern in review_patterns:
            match = re.search(pattern, text)
            if match:
                process["review_process"] = match.group(0).strip()
                break

        publicity_patterns = [
            r'(?:公示|公告|公布).{0,5}(\d+).{0,2}(?:个工作日|天)',
            r'(?:公示期|公告期)[：:]\s*(.+?)[\n\r，。；]',
        ]
        for pattern in publicity_patterns:
            match = re.search(pattern, text)
            if match:
                process["publicity_requirement"] = match.group(0).strip()
                break

        return process

    def _extract_materials(self, text: str) -> Dict[str, Any]:
        """
        基于规则提取申报材料

        Args:
            text: 政策文本

        Returns:
            申报材料字典
        """
        materials = {}

        required = []
        required_patterns = [
            r'(?:必备|必须|应当|需要).{0,5}(?:提交|提供|报送|递交).{0,5}[\u4e00-\u9fff]+(?:表|报告|证明|复印件|原件|文件|材料)',
            r'(?:申请表|申报书|营业执照|审计报告|财务报表|合同|协议|证明材料)',
        ]
        for pattern in required_patterns:
            matches = re.findall(pattern, text)
            required.extend(matches)
        if required:
            materials["required_materials"] = list(set(required))

        deadline_patterns = [
            r'(?:截止|最后|申报|提交).{0,5}(?:日期|时间|期限)[：:]\s*(\d{4}年\d{1,2}月\d{1,2}日)',
            r'(?:于|在|截至).{0,5}(\d{4}年\d{1,2}月\d{1,2}日).{0,5}(?:前|之前|止|截止)',
            r'(?:申报|申请).{0,5}(?:截止|期限).{0,5}(\d{4}[-/]\d{1,2}[-/]\d{1,2})',
        ]
        for pattern in deadline_patterns:
            match = re.search(pattern, text)
            if match:
                materials["submission_deadline"] = match.group(1).strip()
                break

        format_patterns = [
            r'(?:材料|文件).{0,5}(?:格式|要求)[：:]\s*(.+?)[\n\r，。；]',
            r'(?:纸质|电子|原件|复印件|盖章|签字)',
        ]
        for pattern in format_patterns:
            match = re.search(pattern, text)
            if match:
                materials["material_format"] = match.group(0).strip()
                break

        return materials

    def _extract_contact_info(self, text: str) -> Dict[str, Any]:
        """
        基于规则提取联系方式

        Args:
            text: 政策文本

        Returns:
            联系方式字典
        """
        contact = {}

        dept_patterns = [
            r'(?:主管|牵头|负责|受理).{0,5}(?:部门|单位|机构)[：:]\s*(.+?)[\n\r，。；]',
            r'(?:由|归口).{0,5}([\u4e00-\u9fff]{2,20}(?:局|委|办|厅|处|科|中心)).{0,5}(?:负责|主管|受理)',
        ]
        for pattern in dept_patterns:
            match = re.search(pattern, text)
            if match:
                contact["competent_department"] = match.group(1).strip() if match.lastindex else match.group(0).strip()
                break

        phone_patterns = [
            r'(?:联系电话|咨询电话|热线|电话)[：:]\s*([\d\-]+)',
            r'(\d{3,4}[-\s]?\d{7,8})',
        ]
        for pattern in phone_patterns:
            match = re.search(pattern, text)
            if match:
                contact["contact_phone"] = match.group(1).strip()
                break

        person_patterns = [
            r'(?:联系人|咨询人|经办人)[：:]\s*(.+?)[\n\r，。；]',
        ]
        for pattern in person_patterns:
            match = re.search(pattern, text)
            if match:
                contact["contact_person"] = match.group(1).strip()
                break

        address_patterns = [
            r'(?:地址|办公地址|联系地址)[：:]\s*(.+?)[\n\r，。；]',
        ]
        for pattern in address_patterns:
            match = re.search(pattern, text)
            if match:
                contact["contact_address"] = match.group(1).strip()
                break

        platform_patterns = [
            r'(?:网上|在线|电子).{0,5}(?:平台|系统|网站|门户)[：:]\s*(.+?)[\n\r，。；]',
            r'(?:https?://\S+)',
        ]
        for pattern in platform_patterns:
            match = re.search(pattern, text)
            if match:
                contact["online_platform"] = match.group(1).strip() if match.lastindex else match.group(0).strip()
                break

        return contact

    def _llm_extract_elements(self, text: str, policy_type: str) -> Dict[str, Any]:
        """
        LLM补充提取政策要素

        Args:
            text: 政策文本
            policy_type: 政策类型

        Returns:
            LLM提取的政策要素
        """
        if not self._llm_client:
            return {}

        try:
            prompt = f"""请从以下政策文件中提取关键要素，政策类型为：{self._get_policy_type_label(policy_type)}

政策内容：
{text[:3000]}

请以JSON格式返回提取结果，格式如下：
{{
    "declaration_conditions": {{
        "entity_type": "申报主体类型",
        "registration_requirement": "注册登记要求",
        "operating_years": "经营年限要求",
        "revenue_requirement": "营收要求",
        "industry_requirement": "行业要求",
        "certification_requirement": "资质认证要求",
        "other_conditions": "其他条件"
    }},
    "support_content": {{
        "support_type": "支持方式",
        "support_amount": "支持金额/比例",
        "support_duration": "支持期限",
        "support_quota": "支持名额/额度"
    }},
    "declaration_process": {{
        "declaration_method": "申报方式",
        "declaration_platform": "申报平台",
        "declaration_steps": ["步骤1", "步骤2"],
        "review_process": "审核流程",
        "publicity_requirement": "公示要求"
    }},
    "declaration_materials": {{
        "required_materials": ["材料1", "材料2"],
        "optional_materials": ["可选材料1"],
        "material_format": "材料格式要求",
        "submission_deadline": "提交截止日期"
    }},
    "contact_info": {{
        "competent_department": "主管部门",
        "contact_person": "联系人",
        "contact_phone": "联系电话",
        "contact_address": "联系地址",
        "online_platform": "网上平台"
    }}
}}

仅返回JSON，不要其他内容。如某字段无法提取，设为null。"""

            response = self._llm_client.generate(prompt)
            if not response:
                return {}

            result = json.loads(response)
            cleaned = {}
            for key, value in result.items():
                if isinstance(value, dict):
                    cleaned[key] = {k: v for k, v in value.items() if v is not None}
                else:
                    cleaned[key] = value

            return cleaned

        except Exception as e:
            logger.warning("LLM policy element extraction failed: %s", str(e))
            return {}

    def _calculate_completeness(self, elements: Dict[str, Any]) -> Dict[str, Any]:
        """
        计算要素提取完整度

        Args:
            elements: 已提取的要素

        Returns:
            完整度评估结果
        """
        policy_elements = self._ontology.get_policy_elements()
        total_fields = 0
        extracted_fields = 0
        section_details = {}

        for section_key, section_def in policy_elements.items():
            section_fields = section_def.get("fields", [])
            section_data = elements.get(section_key, {})

            if isinstance(section_data, dict):
                filled = sum(1 for f in section_fields if section_data.get(f["key"]))
                total = len(section_fields)
            else:
                filled = 1 if section_data else 0
                total = 1

            total_fields += total
            extracted_fields += filled
            section_details[section_key] = {
                "label": section_def["label"],
                "total": total,
                "extracted": filled,
                "rate": round(filled / total, 4) if total > 0 else 0,
            }

        overall = round(extracted_fields / total_fields, 4) if total_fields > 0 else 0

        return {
            "overall": overall,
            "overall_label": f"{overall * 100:.1f}%",
            "total_fields": total_fields,
            "extracted_fields": extracted_fields,
            "sections": section_details,
        }

    def get_policy_types(self) -> Dict[str, str]:
        """获取支持的政策类型"""
        return {
            "subsidy": "补贴资助类",
            "tax": "税收优惠类",
            "qualification": "资质认定类",
            "funding": "融资支持类",
            "talent": "人才政策类",
        }

    def get_policy_elements(self) -> Dict[str, Any]:
        """获取政策要素定义"""
        return self._ontology.get_policy_elements()
