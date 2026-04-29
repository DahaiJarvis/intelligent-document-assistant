"""
医疗行业本体定义

定义医疗领域核心概念、实体类型、关系类型、病历字段体系和临床合规规则，
为病历自动结构化、临床试验文档合规检查提供领域知识支撑。

核心设计理念：
1. 本体驱动：以本体约束LLM输出，确保实体/关系识别的医疗一致性
2. 规则可配：临床合规规则库支持热更新，无需重启服务
3. 三层架构：本体层(概念定义) + 规则层(确定性逻辑) + 推理层(LLM模糊判断)

覆盖范围：
- 病历结构化：门诊病历/住院病历/急诊病历
- 临床试验合规：FDA 21 CFR Part 11 / NMPA GCP
- 医学术语：ICD-10疾病编码/药品ATC分类/检查检验项目
"""

from typing import Any, Dict, List, Optional
from app.utils.logger import logger


MEDICAL_ENTITY_TYPES = {
    "disease": {
        "label": "疾病",
        "description": "诊断的疾病名称，对应ICD-10编码体系",
        "examples": ["2型糖尿病", "高血压病", "冠状动脉粥样硬化性心脏病", "急性上呼吸道感染"],
    },
    "symptom": {
        "label": "症状",
        "description": "患者主观感受和客观体征",
        "examples": ["头痛", "发热", "咳嗽", "胸闷", "恶心", "呕吐"],
    },
    "medication": {
        "label": "药品",
        "description": "处方药品名称，对应ATC分类体系",
        "examples": ["阿莫西林胶囊", "硝苯地平缓释片", "二甲双胍片", "阿托伐他汀钙片"],
    },
    "examination": {
        "label": "检查检验",
        "description": "实验室检验和影像学检查项目",
        "examples": ["血常规", "肝功能", "心电图", "胸部CT", "腹部B超"],
    },
    "procedure": {
        "label": "手术/操作",
        "description": "手术治疗和医疗操作",
        "examples": ["阑尾切除术", "冠脉支架植入术", "胃镜检查", "气管插管"],
    },
    "body_part": {
        "label": "身体部位",
        "description": "解剖学部位",
        "examples": ["左心室", "右肺下叶", "胃窦部", "腰椎"],
    },
    "patient": {
        "label": "患者",
        "description": "就诊患者信息",
        "examples": ["张某", "患者", "该患者"],
    },
    "doctor": {
        "label": "医师",
        "description": "接诊医师、主治医师等",
        "examples": ["李主任", "王主治医师", "赵住院医师"],
    },
    "department": {
        "label": "科室",
        "description": "临床科室",
        "examples": ["心内科", "呼吸科", "普外科", "急诊科"],
    },
    "dosage": {
        "label": "剂量",
        "description": "药品用法用量",
        "examples": ["0.5g每日三次", "10mg每日一次", "5ml每日两次"],
    },
    "test_result": {
        "label": "检验结果",
        "description": "检验指标及其数值",
        "examples": ["白细胞12.5x10^9/L", "血红蛋白110g/L", "空腹血糖7.8mmol/L"],
    },
    "vital_sign": {
        "label": "生命体征",
        "description": "体温/脉搏/呼吸/血压等生命体征",
        "examples": ["体温37.5度", "脉搏80次/分", "血压140/90mmHg"],
    },
}

MEDICAL_RELATION_TYPES = {
    "diagnosed_with": {
        "label": "诊断为",
        "description": "患者被诊断为某疾病",
        "source_types": ["patient"],
        "target_types": ["disease"],
    },
    "complains_of": {
        "label": "主诉",
        "description": "患者主诉症状",
        "source_types": ["patient"],
        "target_types": ["symptom"],
    },
    "prescribed": {
        "label": "处方",
        "description": "医师为患者开具药品",
        "source_types": ["doctor"],
        "target_types": ["medication"],
    },
    "ordered_exam": {
        "label": "开具检查",
        "description": "医师为患者开具检查检验",
        "source_types": ["doctor"],
        "target_types": ["examination"],
    },
    "performed": {
        "label": "执行操作",
        "description": "医师为患者执行手术/操作",
        "source_types": ["doctor"],
        "target_types": ["procedure"],
    },
    "treats": {
        "label": "治疗",
        "description": "药品/操作用于治疗疾病",
        "source_types": ["medication", "procedure"],
        "target_types": ["disease"],
    },
    "located_at": {
        "label": "位于",
        "description": "疾病/操作发生部位",
        "source_types": ["disease", "procedure"],
        "target_types": ["body_part"],
    },
    "has_result": {
        "label": "结果为",
        "description": "检查检验的结果",
        "source_types": ["examination"],
        "target_types": ["test_result"],
    },
    "belongs_to": {
        "label": "属于",
        "description": "患者就诊科室",
        "source_types": ["patient"],
        "target_types": ["department"],
    },
    "has_dosage": {
        "label": "用法用量",
        "description": "药品的用法用量",
        "source_types": ["medication"],
        "target_types": ["dosage"],
    },
}

MEDICAL_RECORD_FIELDS = {
    "outpatient": {
        "label": "门诊病历",
        "sections": {
            "basic_info": {
                "label": "基本信息",
                "fields": {
                    "patient_name": {"label": "患者姓名", "type": "text", "required": True},
                    "gender": {"label": "性别", "type": "enum", "options": ["男", "女"], "required": True},
                    "age": {"label": "年龄", "type": "text", "required": True},
                    "id_number": {"label": "身份证号", "type": "text", "required": False},
                    "visit_date": {"label": "就诊日期", "type": "date", "required": True},
                    "visit_number": {"label": "门诊号", "type": "text", "required": False},
                },
            },
            "chief_complaint": {
                "label": "主诉",
                "fields": {
                    "chief_complaint": {"label": "主诉", "type": "text", "required": True},
                    "duration": {"label": "病程", "type": "text", "required": False},
                },
            },
            "present_illness": {
                "label": "现病史",
                "fields": {
                    "onset_time": {"label": "发病时间", "type": "text", "required": False},
                    "onset_mode": {"label": "起病方式", "type": "text", "required": False},
                    "main_symptoms": {"label": "主要症状", "type": "text", "required": True},
                    "accompanying_symptoms": {"label": "伴随症状", "type": "text", "required": False},
                    "symptom_progression": {"label": "病情演变", "type": "text", "required": False},
                    "treatment_history": {"label": "诊治经过", "type": "text", "required": False},
                },
            },
            "past_history": {
                "label": "既往史",
                "fields": {
                    "past_diseases": {"label": "既往疾病", "type": "text", "required": False},
                    "surgery_history": {"label": "手术史", "type": "text", "required": False},
                    "allergy_history": {"label": "过敏史", "type": "text", "required": True},
                    "medication_history": {"label": "用药史", "type": "text", "required": False},
                },
            },
            "physical_exam": {
                "label": "体格检查",
                "fields": {
                    "body_temperature": {"label": "体温", "type": "text", "required": False},
                    "pulse": {"label": "脉搏", "type": "text", "required": False},
                    "blood_pressure": {"label": "血压", "type": "text", "required": False},
                    "respiratory_rate": {"label": "呼吸频率", "type": "text", "required": False},
                    "physical_findings": {"label": "专科检查", "type": "text", "required": False},
                },
            },
            "diagnosis": {
                "label": "诊断",
                "fields": {
                    "primary_diagnosis": {"label": "主要诊断", "type": "text", "required": True},
                    "secondary_diagnosis": {"label": "次要诊断", "type": "text", "required": False},
                    "icd_code": {"label": "ICD编码", "type": "text", "required": False},
                },
            },
            "treatment_plan": {
                "label": "处理意见",
                "fields": {
                    "prescriptions": {"label": "处方", "type": "text", "required": False},
                    "examinations": {"label": "检查", "type": "text", "required": False},
                    "referrals": {"label": "转诊", "type": "text", "required": False},
                    "follow_up": {"label": "复诊建议", "type": "text", "required": False},
                },
            },
            "doctor_info": {
                "label": "医师信息",
                "fields": {
                    "attending_doctor": {"label": "接诊医师", "type": "text", "required": True},
                    "department": {"label": "科室", "type": "text", "required": True},
                },
            },
        },
    },
    "inpatient": {
        "label": "住院病历",
        "sections": {
            "basic_info": {
                "label": "基本信息",
                "fields": {
                    "patient_name": {"label": "患者姓名", "type": "text", "required": True},
                    "gender": {"label": "性别", "type": "enum", "options": ["男", "女"], "required": True},
                    "age": {"label": "年龄", "type": "text", "required": True},
                    "admission_date": {"label": "入院日期", "type": "date", "required": True},
                    "discharge_date": {"label": "出院日期", "type": "date", "required": False},
                    "admission_number": {"label": "住院号", "type": "text", "required": True},
                    "ward": {"label": "病区", "type": "text", "required": False},
                    "bed_number": {"label": "床号", "type": "text", "required": False},
                },
            },
            "admission_diagnosis": {
                "label": "入院诊断",
                "fields": {
                    "primary_diagnosis": {"label": "主要诊断", "type": "text", "required": True},
                    "secondary_diagnosis": {"label": "其他诊断", "type": "text", "required": False},
                },
            },
            "discharge_diagnosis": {
                "label": "出院诊断",
                "fields": {
                    "primary_diagnosis": {"label": "主要诊断", "type": "text", "required": True},
                    "secondary_diagnosis": {"label": "其他诊断", "type": "text", "required": False},
                    "complications": {"label": "并发症", "type": "text", "required": False},
                },
            },
            "treatment_summary": {
                "label": "治疗经过",
                "fields": {
                    "treatment_course": {"label": "治疗过程", "type": "text", "required": True},
                    "surgery_performed": {"label": "手术情况", "type": "text", "required": False},
                    "medications_used": {"label": "用药情况", "type": "text", "required": False},
                },
            },
            "discharge_instructions": {
                "label": "出院医嘱",
                "fields": {
                    "discharge_medications": {"label": "出院带药", "type": "text", "required": False},
                    "follow_up_plan": {"label": "随访计划", "type": "text", "required": False},
                    "lifestyle_advice": {"label": "生活建议", "type": "text", "required": False},
                },
            },
        },
    },
}

CLINICAL_COMPLIANCE_RULES = {
    "FDA_21_CFR_Part11": {
        "label": "FDA 21 CFR Part 11",
        "description": "美国FDA电子记录和电子签名法规",
        "rules": [
            {
                "rule_id": "FDA_001",
                "name": "电子签名要求",
                "category": "electronic_signature",
                "severity": "high",
                "description": "电子记录必须包含电子签名，签名应与签名者关联",
                "check_points": ["电子签名是否存在", "签名者身份是否可验证", "签名时间戳是否记录"],
            },
            {
                "rule_id": "FDA_002",
                "name": "审计追踪",
                "category": "audit_trail",
                "severity": "high",
                "description": "系统应提供安全的审计追踪，记录操作者对电子记录的创建/修改/删除",
                "check_points": ["审计追踪是否启用", "操作记录是否完整", "审计日志是否不可篡改"],
            },
            {
                "rule_id": "FDA_003",
                "name": "访问控制",
                "category": "access_control",
                "severity": "high",
                "description": "系统应有适当的访问控制，确保只有授权人员才能访问电子记录",
                "check_points": ["用户认证机制", "权限分级管理", "会话超时控制"],
            },
            {
                "rule_id": "FDA_004",
                "name": "数据完整性",
                "category": "data_integrity",
                "severity": "high",
                "description": "电子记录应保证数据的完整性，防止未经授权的修改",
                "check_points": ["数据校验机制", "备份恢复策略", "数据加密存储"],
            },
            {
                "rule_id": "FDA_005",
                "name": "系统验证",
                "category": "system_validation",
                "severity": "medium",
                "description": "计算机化系统应经过验证，确保系统功能符合预期",
                "check_points": ["验证文档是否完整", "验证测试是否通过", "变更控制是否执行"],
            },
        ],
    },
    "NMPA_GCP": {
        "label": "NMPA GCP",
        "description": "中国药物临床试验质量管理规范",
        "rules": [
            {
                "rule_id": "NMPA_001",
                "name": "知情同意书",
                "category": "informed_consent",
                "severity": "high",
                "description": "受试者必须签署知情同意书后方可参与临床试验",
                "check_points": ["知情同意书是否存在", "签署日期是否在筛选前", "版本号是否正确"],
            },
            {
                "rule_id": "NMPA_002",
                "name": "伦理委员会批准",
                "category": "ethics_approval",
                "severity": "high",
                "description": "临床试验方案须经伦理委员会批准后方可实施",
                "check_points": ["伦理批件是否存在", "批准日期是否在首例入组前", "批件是否在有效期内"],
            },
            {
                "rule_id": "NMPA_003",
                "name": "不良事件记录",
                "category": "adverse_event",
                "severity": "high",
                "description": "所有不良事件应如实记录并及时报告",
                "check_points": ["不良事件记录是否完整", "严重不良事件是否及时报告", "因果关系判断是否合理"],
            },
            {
                "rule_id": "NMPA_004",
                "name": "方案依从性",
                "category": "protocol_compliance",
                "severity": "high",
                "description": "临床试验应严格按照方案执行",
                "check_points": ["方案偏离是否记录", "偏离原因是否合理", "修正方案是否经伦理批准"],
            },
            {
                "rule_id": "NMPA_005",
                "name": "试验药品管理",
                "category": "drug_management",
                "severity": "high",
                "description": "试验药品的接收/储存/分发/回收应有完整记录",
                "check_points": ["药品接收记录是否完整", "储存条件是否符合要求", "分发回收记录是否一致"],
            },
            {
                "rule_id": "NMPA_006",
                "name": "数据管理",
                "category": "data_management",
                "severity": "high",
                "description": "临床试验数据应真实/完整/可溯源",
                "check_points": ["CRF填写是否及时", "数据修改是否有审计追踪", "源数据核查是否完成"],
            },
            {
                "rule_id": "NMPA_007",
                "name": "研究者资质",
                "category": "investigator_qualification",
                "severity": "medium",
                "description": "研究者应具备相应资质和经验",
                "check_points": ["研究者简历是否更新", "GCP培训证书是否有效", "授权分工表是否签署"],
            },
            {
                "rule_id": "NMPA_008",
                "name": "受试者隐私保护",
                "category": "privacy_protection",
                "severity": "high",
                "description": "受试者个人信息应严格保密",
                "check_points": ["是否使用受试者编号代替姓名", "数据传输是否加密", "访问权限是否受限"],
            },
        ],
    },
}


class MedicalOntology:
    """
    医疗行业本体管理器

    提供医疗领域本体查询、实体类型校验、关系类型校验、病历字段查询、
    临床合规规则查询等功能。
    """

    def __init__(self):
        self._entity_types = MEDICAL_ENTITY_TYPES
        self._relation_types = MEDICAL_RELATION_TYPES
        self._record_fields = MEDICAL_RECORD_FIELDS
        self._compliance_rules = CLINICAL_COMPLIANCE_RULES

    def get_entity_types(self) -> Dict[str, Any]:
        """获取医疗实体类型体系"""
        return self._entity_types

    def get_relation_types(self) -> Dict[str, Any]:
        """获取医疗关系类型体系"""
        return self._relation_types

    def get_record_fields(self, record_type: Optional[str] = None) -> Dict[str, Any]:
        """
        获取病历字段定义

        Args:
            record_type: 病历类型(outpatient/inpatient)，为None时返回全部

        Returns:
            病历字段定义
        """
        if record_type is None:
            return self._record_fields
        return self._record_fields.get(record_type, {})

    def get_compliance_rules(self, framework: Optional[str] = None) -> Dict[str, Any]:
        """
        获取临床合规规则

        Args:
            framework: 合规框架(FDA_21_CFR_Part11/NMPA_GCP)，为None时返回全部

        Returns:
            合规规则定义
        """
        if framework is None:
            return self._compliance_rules
        return self._compliance_rules.get(framework, {})

    def get_all_compliance_rules_flat(self) -> List[Dict[str, Any]]:
        """获取所有合规规则的扁平列表"""
        all_rules = []
        for framework_key, framework_def in self._compliance_rules.items():
            for rule in framework_def.get("rules", []):
                all_rules.append({
                    **rule,
                    "framework": framework_key,
                    "framework_label": framework_def["label"],
                })
        return all_rules

    def validate_entity_type(self, entity_type: str) -> bool:
        """校验实体类型是否在医疗本体中定义"""
        return entity_type in self._entity_types

    def validate_relation_type(self, relation_type: str) -> bool:
        """校验关系类型是否在医疗本体中定义"""
        return relation_type in self._relation_types

    def get_ner_prompt_context(self) -> str:
        """生成NER Prompt中的本体约束上下文"""
        lines = ["医疗领域实体类型定义："]
        for type_key, type_def in self._entity_types.items():
            examples = "、".join(type_def["examples"][:3])
            lines.append(f"- {type_key}({type_def['label']}): {type_def['description']}，例如：{examples}")
        return "\n".join(lines)

    def get_re_prompt_context(self) -> str:
        """生成RE Prompt中的关系类型约束上下文"""
        lines = ["医疗领域关系类型定义："]
        for rel_key, rel_def in self._relation_types.items():
            lines.append(f"- {rel_key}({rel_def['label']}): {rel_def['description']}")
        return "\n".join(lines)

    def classify_record_type(self, text: str) -> str:
        """
        自动分类病历类型

        Args:
            text: 病历文本

        Returns:
            病历类型(outpatient/inpatient)
        """
        inpatient_keywords = ["入院", "出院", "住院", "病区", "床号", "住院号", "病程记录"]
        outpatient_keywords = ["门诊", "就诊", "门诊号", "复诊"]

        inpatient_score = sum(1 for kw in inpatient_keywords if kw in text)
        outpatient_score = sum(1 for kw in outpatient_keywords if kw in text)

        if inpatient_score > outpatient_score:
            return "inpatient"
        return "outpatient"

    def get_record_type_labels(self) -> Dict[str, str]:
        """获取病历类型标签"""
        return {key: val["label"] for key, val in self._record_fields.items()}

    def get_compliance_frameworks(self) -> Dict[str, str]:
        """获取合规框架列表"""
        return {key: val["label"] for key, val in self._compliance_rules.items()}
