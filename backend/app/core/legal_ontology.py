"""
法律行业本体定义

定义法律领域核心概念、实体类型、关系类型、合同类型体系和风险规则，
为合同版本对比、判例智能匹配、合同风险标注提供领域知识支撑。

核心设计理念：
1. 本体驱动：以本体约束LLM输出，确保实体/关系识别的法律一致性
2. 规则可配：风险条款规则库支持热更新，无需重启服务
3. 三层架构：本体层(概念定义) + 规则层(确定性逻辑) + 推理层(LLM模糊判断)

覆盖范围：
- 8+合同类型：采购/销售/劳务/技术/租赁/承揽/运输/委托
- 判例要素：案由/事实/争议焦点/裁判结果/法律依据
- 风险规则：合同风险条款识别规则库
"""

from typing import Any, Dict, List, Optional
from app.utils.logger import logger


LEGAL_ENTITY_TYPES = {
    "party": {
        "label": "当事人",
        "description": "合同或案件中的当事人，包括自然人和法人",
        "examples": ["甲方", "乙方", "原告", "被告", "上诉人", "被上诉人"],
    },
    "natural_person": {
        "label": "自然人",
        "description": "具有民事权利能力和民事行为能力的个人",
        "examples": ["张三", "李四", "王五"],
    },
    "legal_person": {
        "label": "法人",
        "description": "具有民事权利能力和民事行为能力的组织",
        "examples": ["华为技术有限公司", "阿里巴巴集团控股有限公司"],
    },
    "contract": {
        "label": "合同/协议",
        "description": "民事主体之间设立、变更、终止民事权利义务关系的协议",
        "examples": ["采购合同", "劳动合同", "技术服务合同"],
    },
    "clause": {
        "label": "条款",
        "description": "合同中的具体约定事项",
        "examples": ["违约责任条款", "保密条款", "争议解决条款"],
    },
    "legal_basis": {
        "label": "法律依据",
        "description": "法律法规的具体条文",
        "examples": ["《民法典》第584条", "《劳动合同法》第47条"],
    },
    "case_cause": {
        "label": "案由",
        "description": "案件性质和类别的概括",
        "examples": ["合同纠纷", "劳动争议", "侵权责任纠纷"],
    },
    "court": {
        "label": "法院",
        "description": "行使审判权的国家机关",
        "examples": ["北京市朝阳区人民法院", "最高人民法院"],
    },
    "amount": {
        "label": "金额",
        "description": "合同金额、诉讼标的额等",
        "examples": ["100万元", "50万元"],
    },
    "date": {
        "label": "日期",
        "description": "合同签订日期、履行期限、诉讼时效等",
        "examples": ["2024年1月1日", "2024年12月31日"],
    },
    "location": {
        "label": "地点",
        "description": "合同履行地、签订地、管辖地等",
        "examples": ["北京市朝阳区", "上海市浦东新区"],
    },
    "intellectual_property": {
        "label": "知识产权",
        "description": "专利权、商标权、著作权等知识产权",
        "examples": ["发明专利ZL202310000001.X", "商标注册号12345678"],
    },
}

LEGAL_RELATION_TYPES = {
    "signs": {
        "label": "签署",
        "description": "当事人签署合同/协议",
        "source_types": ["party", "natural_person", "legal_person"],
        "target_types": ["contract"],
    },
    "breaches": {
        "label": "违约",
        "description": "当事人违反合同约定",
        "source_types": ["party"],
        "target_types": ["contract", "clause"],
    },
    "sues": {
        "label": "起诉",
        "description": "当事人向法院提起诉讼",
        "source_types": ["party"],
        "target_types": ["case_cause", "court"],
    },
    "governs": {
        "label": "管辖",
        "description": "法院对案件的管辖权",
        "source_types": ["court"],
        "target_types": ["case_cause"],
    },
    "cites": {
        "label": "引用",
        "description": "合同/判决引用法律依据",
        "source_types": ["contract", "clause", "case_cause"],
        "target_types": ["legal_basis"],
    },
    "owns": {
        "label": "拥有",
        "description": "当事人拥有知识产权等权利",
        "source_types": ["party", "legal_person"],
        "target_types": ["intellectual_property"],
    },
    "pays": {
        "label": "支付",
        "description": "当事人支付金额",
        "source_types": ["party"],
        "target_types": ["amount"],
    },
    "performs_at": {
        "label": "履行于",
        "description": "合同在特定地点履行",
        "source_types": ["contract"],
        "target_types": ["location"],
    },
    "valid_from": {
        "label": "生效于",
        "description": "合同/条款的生效日期",
        "source_types": ["contract", "clause"],
        "target_types": ["date"],
    },
    "represents": {
        "label": "代理",
        "description": "一方代理另一方行事",
        "source_types": ["party", "natural_person", "legal_person"],
        "target_types": ["party", "natural_person", "legal_person"],
    },
}

LEGAL_CONTRACT_TYPES = {
    "purchase_contract": {
        "label": "采购合同",
        "description": "买方与卖方就商品采购达成的合同",
        "sub_types": {
            "goods_purchase": "货物采购合同",
            "equipment_purchase": "设备采购合同",
            "material_purchase": "原材料采购合同",
        },
        "key_clauses": [
            "标的物", "数量与质量", "价款与支付", "交付方式",
            "验收标准", "违约责任", "质量保证", "保密条款",
            "知识产权", "不可抗力", "争议解决", "合同变更",
        ],
        "risk_focus": ["质量标准模糊", "验收条件缺失", "付款条件不对等", "知识产权归属不明"],
    },
    "sales_contract": {
        "label": "销售合同",
        "description": "卖方与买方就商品销售达成的合同",
        "sub_types": {
            "product_sales": "产品销售合同",
            "agent_sales": "代理销售合同",
            "distribution": "经销合同",
        },
        "key_clauses": [
            "标的物", "数量与质量", "价款与支付", "交付方式",
            "所有权转移", "风险转移", "售后服务", "违约责任",
            "保密条款", "知识产权", "不可抗力", "争议解决",
        ],
        "risk_focus": ["所有权保留条款缺失", "风险转移时点不明", "售后服务范围不清"],
    },
    "labor_contract": {
        "label": "劳动合同",
        "description": "用人单位与劳动者确立劳动关系的合同",
        "sub_types": {
            "fixed_term": "固定期限劳动合同",
            "open_ended": "无固定期限劳动合同",
            "project_based": "以完成一定工作任务为期限的劳动合同",
        },
        "key_clauses": [
            "合同期限", "工作内容", "工作地点", "工作时间",
            "劳动报酬", "社会保险", "劳动保护", "竞业限制",
            "保密义务", "培训约定", "合同解除", "违约责任",
        ],
        "risk_focus": ["试用期超法定上限", "竞业限制补偿不足", "加班工资约定不合规", "社保缴纳约定违法"],
    },
    "tech_contract": {
        "label": "技术合同",
        "description": "技术开发、转让、咨询或服务合同",
        "sub_types": {
            "tech_development": "技术开发合同",
            "tech_transfer": "技术转让合同",
            "tech_consulting": "技术咨询合同",
            "tech_service": "技术服务合同",
        },
        "key_clauses": [
            "技术内容", "技术标准", "开发计划", "验收标准",
            "价款与支付", "知识产权归属", "技术秘密", "后续改进",
            "违约责任", "保密条款", "风险负担", "争议解决",
        ],
        "risk_focus": ["知识产权归属约定不明", "技术秘密保护不足", "后续改进成果归属不清", "验收标准不明确"],
    },
    "lease_contract": {
        "label": "租赁合同",
        "description": "出租人将租赁物交付承租人使用、收益的合同",
        "sub_types": {
            "property_lease": "房屋租赁合同",
            "equipment_lease": "设备租赁合同",
            "vehicle_lease": "车辆租赁合同",
        },
        "key_clauses": [
            "租赁物", "租赁期限", "租金", "押金",
            "维修义务", "转租约定", "优先购买权", "违约责任",
            "合同解除", "不可抗力", "争议解决", "合同续签",
        ],
        "risk_focus": ["租赁期限超法定上限", "维修义务约定不明", "转租限制过严或过松", "优先购买权条款缺失"],
    },
    "contracting_contract": {
        "label": "承揽合同",
        "description": "承揽人按照定作人的要求完成工作、交付工作成果的合同",
        "sub_types": {
            "processing": "加工合同",
            "customization": "定作合同",
            "repair": "修理合同",
            "testing": "检验合同",
        },
        "key_clauses": [
            "承揽项目", "技术要求", "材料提供", "验收标准",
            "报酬与支付", "交付时间", "质量保证", "违约责任",
            "保密条款", "知识产权", "风险负担", "争议解决",
        ],
        "risk_focus": ["验收标准不明确", "材料损耗责任不清", "知识产权归属不明"],
    },
    "transport_contract": {
        "label": "运输合同",
        "description": "承运人将货物或旅客运输到约定地点的合同",
        "sub_types": {
            "freight_transport": "货物运输合同",
            "passenger_transport": "旅客运输合同",
            "multimodal_transport": "多式联运合同",
        },
        "key_clauses": [
            "运输货物", "起运地与目的地", "运输方式", "运输期限",
            "运费与支付", "货物保险", "货物装卸", "货物毁损责任",
            "违约责任", "不可抗力", "争议解决", "合同变更",
        ],
        "risk_focus": ["货物毁损责任限制过宽", "保险条款缺失", "迟延交付责任不明"],
    },
    "entrust_contract": {
        "label": "委托合同",
        "description": "委托人和受托人约定由受托人处理委托人事务的合同",
        "sub_types": {
            "general_entrust": "一般委托合同",
            "agency": "代理合同",
            "intermediary": "居间合同",
        },
        "key_clauses": [
            "委托事项", "委托权限", "委托期限", "报酬与支付",
            "费用承担", "转委托", "报告义务", "违约责任",
            "合同解除", "保密条款", "利益冲突", "争议解决",
        ],
        "risk_focus": ["委托权限约定不明", "转委托限制缺失", "利益冲突条款缺失", "费用承担约定不清"],
    },
}

LEGAL_RISK_RULES = [
    {
        "rule_id": "LR001",
        "name": "违约责任不对等",
        "category": "unfair_clause",
        "contract_types": ["purchase_contract", "sales_contract", "tech_contract", "contracting_contract"],
        "pattern_keywords": ["违约", "违约金", "赔偿", "罚金", "滞纳金"],
        "description": "合同中仅约定一方违约责任，或双方违约责任明显不对等",
        "check_logic": "检查违约责任条款是否仅约束一方，或双方违约金比例差异超过3倍",
        "legal_basis": "《民法典》第497条：格式条款提供方不合理免除或减轻其责任的，该条款无效",
        "risk_level": "high",
    },
    {
        "rule_id": "LR002",
        "name": "管辖约定不利",
        "category": "jurisdiction_risk",
        "contract_types": ["purchase_contract", "sales_contract", "lease_contract", "tech_contract"],
        "pattern_keywords": ["管辖", "起诉", "诉讼", "仲裁", "法院"],
        "description": "争议解决条款约定在对方所在地管辖，增加维权成本",
        "check_logic": "检查管辖约定是否为对方所在地法院或仲裁机构",
        "legal_basis": "《民事诉讼法》第35条：合同纠纷的当事人可以书面协议选择管辖法院",
        "risk_level": "medium",
    },
    {
        "rule_id": "LR003",
        "name": "知识产权归属不明",
        "category": "ip_risk",
        "contract_types": ["tech_contract", "contracting_contract", "entrust_contract"],
        "pattern_keywords": ["知识产权", "专利", "著作权", "商标", "技术成果", "归属"],
        "description": "技术合同/承揽合同中未明确约定知识产权归属",
        "check_logic": "检查是否存在知识产权归属条款，以及归属约定是否明确",
        "legal_basis": "《民法典》第860条：合作开发完成的发明创造，申请专利的权利属于合作开发的当事人共有",
        "risk_level": "high",
    },
    {
        "rule_id": "LR004",
        "name": "保密条款缺失或不完善",
        "category": "confidentiality_risk",
        "contract_types": ["tech_contract", "entrust_contract", "labor_contract", "purchase_contract"],
        "pattern_keywords": ["保密", "商业秘密", "技术秘密", "保密期限", "保密范围"],
        "description": "涉及商业秘密或技术秘密的合同缺少保密条款或保密约定不完善",
        "check_logic": "检查是否存在保密条款，保密范围、期限、违约责任是否明确",
        "legal_basis": "《反不正当竞争法》第9条：经营者不得实施侵犯商业秘密的行为",
        "risk_level": "medium",
    },
    {
        "rule_id": "LR005",
        "name": "合同解除条件不对等",
        "category": "unfair_clause",
        "contract_types": ["purchase_contract", "sales_contract", "lease_contract", "labor_contract"],
        "pattern_keywords": ["解除", "终止", "单方解除", "提前终止"],
        "description": "合同解除权仅赋予一方，或双方解除条件明显不对等",
        "check_logic": "检查合同解除条款是否仅赋予一方解除权",
        "legal_basis": "《民法典》第563条：当事人可以解除合同的法定情形",
        "risk_level": "high",
    },
    {
        "rule_id": "LR006",
        "name": "竞业限制补偿不足",
        "category": "labor_risk",
        "contract_types": ["labor_contract"],
        "pattern_keywords": ["竞业限制", "竞业禁止", "同业竞争", "补偿金"],
        "description": "劳动合同中竞业限制补偿金低于法定标准",
        "check_logic": "检查竞业限制补偿金是否低于劳动者离职前12个月平均工资的30%",
        "legal_basis": "《最高人民法院关于审理劳动争议案件适用法律问题的解释(四)》第6条",
        "risk_level": "high",
    },
    {
        "rule_id": "LR007",
        "name": "不可抗力条款过于宽泛",
        "category": "force_majeure_risk",
        "contract_types": ["purchase_contract", "sales_contract", "transport_contract", "contracting_contract"],
        "pattern_keywords": ["不可抗力", "免责", "自然灾害", "政策变化"],
        "description": "不可抗力条款将政策变化、市场波动等不属于不可抗力的事件纳入免责范围",
        "check_logic": "检查不可抗力条款是否将情势变更等非不可抗力事件纳入",
        "legal_basis": "《民法典》第180条：不可抗力是不能预见、不能避免且不能克服的客观情况",
        "risk_level": "medium",
    },
    {
        "rule_id": "LR008",
        "name": "付款条件过于苛刻",
        "category": "payment_risk",
        "contract_types": ["purchase_contract", "sales_contract", "contracting_contract", "tech_contract"],
        "pattern_keywords": ["付款", "支付", "预付", "尾款", "结算", "账期"],
        "description": "付款条件对一方过于苛刻，如超长账期、过高预付款比例",
        "check_logic": "检查付款节点和比例是否合理，是否存在超长账期(>90天)或过高预付比例(>50%)",
        "legal_basis": "《民法典》第514条：以支付金钱为内容的债，除法律另有规定或者当事人另有约定外，债权人可以请求债务人以实际履行地的法定货币履行",
        "risk_level": "medium",
    },
    {
        "rule_id": "LR009",
        "name": "验收标准缺失或不明确",
        "category": "acceptance_risk",
        "contract_types": ["purchase_contract", "contracting_contract", "tech_contract"],
        "pattern_keywords": ["验收", "检验", "质量标准", "合格", "确认"],
        "description": "合同中缺少验收标准或验收标准不明确，导致交付争议",
        "check_logic": "检查是否存在验收条款，验收标准是否具体可量化",
        "legal_basis": "《民法典》第620条：买受人收到标的物时应当在约定的检验期限内检验",
        "risk_level": "high",
    },
    {
        "rule_id": "LR010",
        "name": "担保条款缺失",
        "category": "guarantee_risk",
        "contract_types": ["purchase_contract", "sales_contract", "lease_contract"],
        "pattern_keywords": ["担保", "保证", "抵押", "质押", "保证金", "押金"],
        "description": "大额合同中缺少担保条款，债权实现缺乏保障",
        "check_logic": "检查合同金额是否较大(>50万)且缺少担保条款",
        "legal_basis": "《民法典》第386条：担保物权人在债务人不履行到期债务时，依法享有就担保财产优先受偿的权利",
        "risk_level": "medium",
    },
    {
        "rule_id": "LR011",
        "name": "试用期约定违法",
        "category": "labor_risk",
        "contract_types": ["labor_contract"],
        "pattern_keywords": ["试用期", "试用", "考察期"],
        "description": "劳动合同试用期超过法定上限或试用期工资低于法定标准",
        "check_logic": "检查试用期长度是否超过合同期限对应的法定上限",
        "legal_basis": "《劳动合同法》第19条：劳动合同期限三个月以上不满一年的，试用期不得超过一个月",
        "risk_level": "high",
    },
    {
        "rule_id": "LR012",
        "name": "单方变更权条款",
        "category": "unfair_clause",
        "contract_types": ["purchase_contract", "sales_contract", "lease_contract", "entrust_contract"],
        "pattern_keywords": ["单方变更", "自行调整", "有权修改", "无需通知"],
        "description": "合同赋予一方单方变更合同核心条款的权利",
        "check_logic": "检查是否存在一方可单方变更合同核心内容的条款",
        "legal_basis": "《民法典》第543条：当事人协商一致，可以变更合同",
        "risk_level": "high",
    },
]

CASE_CAUSE_CATEGORIES = {
    "contract_dispute": {
        "label": "合同纠纷",
        "sub_causes": {
            "sales_contract_dispute": "买卖合同纠纷",
            "purchase_contract_dispute": "采购合同纠纷",
            "labor_contract_dispute": "劳动合同纠纷",
            "tech_contract_dispute": "技术合同纠纷",
            "lease_contract_dispute": "租赁合同纠纷",
            "contracting_dispute": "承揽合同纠纷",
            "transport_dispute": "运输合同纠纷",
            "entrust_dispute": "委托合同纠纷",
        },
    },
    "tort_dispute": {
        "label": "侵权责任纠纷",
        "sub_causes": {
            "ip_tort": "知识产权侵权纠纷",
            "product_liability": "产品责任纠纷",
            "personal_right_tort": "人格权纠纷",
        },
    },
    "labor_dispute": {
        "label": "劳动争议",
        "sub_causes": {
            "wage_dispute": "工资报酬争议",
            "dismissal_dispute": "解除劳动合同争议",
            "work_injury": "工伤待遇争议",
            "non_compete_dispute": "竞业限制争议",
        },
    },
    "ip_dispute": {
        "label": "知识产权纠纷",
        "sub_causes": {
            "patent_dispute": "专利权纠纷",
            "trademark_dispute": "商标权纠纷",
            "copyright_dispute": "著作权纠纷",
            "trade_secret_dispute": "商业秘密纠纷",
        },
    },
    "company_dispute": {
        "label": "公司纠纷",
        "sub_causes": {
            "shareholder_dispute": "股东资格确认纠纷",
            "equity_transfer": "股权转让纠纷",
            "company_resolution": "公司决议纠纷",
        },
    },
}

CASE_ELEMENT_SCHEMA = {
    "case_cause": {
        "label": "案由",
        "description": "案件性质和类别的概括",
        "required": True,
    },
    "facts": {
        "label": "案件事实",
        "description": "案件的基本事实经过",
        "required": True,
        "sub_elements": {
            "parties": "当事人",
            "key_events": "关键事件",
            "amount_involved": "涉及金额",
            "time_line": "时间线",
        },
    },
    "dispute_focus": {
        "label": "争议焦点",
        "description": "双方争议的核心问题",
        "required": True,
    },
    "legal_basis": {
        "label": "法律依据",
        "description": "裁判引用的法律条文",
        "required": True,
    },
    "judgment_result": {
        "label": "裁判结果",
        "description": "法院的判决/裁定结果",
        "required": True,
        "sub_elements": {
            "claims_supported": "支持诉请",
            "claims_rejected": "驳回诉请",
            "compensation_amount": "赔偿金额",
        },
    },
    "court_info": {
        "label": "法院信息",
        "description": "审理法院及审判信息",
        "required": False,
        "sub_elements": {
            "court_name": "法院名称",
            "judgment_date": "裁判日期",
            "case_number": "案号",
            "judgment_type": "文书类型",
        },
    },
}

VERSION_DIFF_TYPES = {
    "text_change": {
        "label": "文本修改",
        "description": "条款文字表述的修改",
        "risk_level": "low",
    },
    "amount_change": {
        "label": "金额变更",
        "description": "合同金额、违约金等数值变更",
        "risk_level": "high",
    },
    "date_change": {
        "label": "日期变更",
        "description": "合同期限、履行日期等变更",
        "risk_level": "medium",
    },
    "clause_add": {
        "label": "新增条款",
        "description": "新增合同条款",
        "risk_level": "medium",
    },
    "clause_delete": {
        "label": "删除条款",
        "description": "删除原有合同条款",
        "risk_level": "high",
    },
    "clause_replace": {
        "label": "条款替换",
        "description": "原有条款被替换为新条款",
        "risk_level": "high",
    },
    "condition_change": {
        "label": "条件变更",
        "description": "合同条件、标准等变更",
        "risk_level": "medium",
    },
    "party_change": {
        "label": "主体变更",
        "description": "合同当事人变更",
        "risk_level": "high",
    },
}


class LegalOntology:
    """
    法律行业本体管理器

    提供法律领域概念定义、合同类型体系、风险规则库、判例要素模式等查询接口。
    采用单例模式管理，确保全局一致性。
    """

    def __init__(self):
        self._entity_types = LEGAL_ENTITY_TYPES
        self._relation_types = LEGAL_RELATION_TYPES
        self._contract_types = LEGAL_CONTRACT_TYPES
        self._risk_rules = LEGAL_RISK_RULES
        self._case_cause_categories = CASE_CAUSE_CATEGORIES
        self._case_element_schema = CASE_ELEMENT_SCHEMA
        self._version_diff_types = VERSION_DIFF_TYPES
        logger.info("LegalOntology initialized")

    def get_entity_types(self) -> Dict[str, Any]:
        return self._entity_types

    def get_relation_types(self) -> Dict[str, Any]:
        return self._relation_types

    def get_contract_types(self) -> Dict[str, Any]:
        return self._contract_types

    def get_risk_rules(self, contract_type: Optional[str] = None) -> List[Dict[str, Any]]:
        if contract_type:
            return [
                rule for rule in self._risk_rules
                if contract_type in rule.get("contract_types", [])
            ]
        return self._risk_rules

    def get_risk_categories(self) -> List[str]:
        categories = set()
        for rule in self._risk_rules:
            categories.add(rule.get("category", ""))
        return sorted(categories)

    def get_case_cause_categories(self) -> Dict[str, Any]:
        return self._case_cause_categories

    def get_case_element_schema(self) -> Dict[str, Any]:
        return self._case_element_schema

    def get_version_diff_types(self) -> Dict[str, Any]:
        return self._version_diff_types

    def get_contract_key_clauses(self, contract_type: str) -> List[str]:
        ct = self._contract_types.get(contract_type, {})
        return ct.get("key_clauses", [])

    def get_contract_risk_focus(self, contract_type: str) -> List[str]:
        ct = self._contract_types.get(contract_type, {})
        return ct.get("risk_focus", [])

    def get_all_contract_type_labels(self) -> Dict[str, str]:
        return {
            key: ct["label"]
            for key, ct in self._contract_types.items()
        }

    def classify_contract_type(self, text: str) -> Dict[str, Any]:
        """
        基于关键词匹配自动分类合同类型

        Args:
            text: 合同文本

        Returns:
            分类结果，包含合同类型和置信度
        """
        type_keywords = {
            "purchase_contract": ["采购", "购买", "买受", "进货", "订购"],
            "sales_contract": ["销售", "出售", "出卖", "经销", "代理销售"],
            "labor_contract": ["劳动", "用工", "聘用", "雇佣", "入职"],
            "tech_contract": ["技术开发", "技术转让", "技术咨询", "技术服务", "软件"],
            "lease_contract": ["租赁", "出租", "承租", "租用"],
            "contracting_contract": ["承揽", "加工", "定作", "修理", "检验"],
            "transport_contract": ["运输", "承运", "货运", "物流", "联运"],
            "entrust_contract": ["委托", "代理", "居间", "受托"],
        }

        best_type = "unknown"
        best_score = 0

        for ct_type, keywords in type_keywords.items():
            score = sum(1 for kw in keywords if kw in text)
            if score > best_score:
                best_score = score
                best_type = ct_type

        confidence = min(best_score / 3.0, 1.0) if best_score > 0 else 0.0

        return {
            "contract_type": best_type,
            "confidence": confidence,
            "label": self._contract_types.get(best_type, {}).get("label", "未知"),
        }

    def validate_entity_type(self, entity_type: str) -> bool:
        return entity_type in self._entity_types

    def validate_relation_type(self, relation_type: str) -> bool:
        return relation_type in self._relation_types

    def get_ner_prompt_context(self) -> str:
        """生成NER任务的提示上下文，包含法律实体类型定义"""
        lines = ["法律领域实体类型定义："]
        for key, defn in self._entity_types.items():
            examples = "、".join(defn["examples"][:3])
            lines.append(f"- {key}({defn['label']}): {defn['description']}。例如: {examples}")
        return "\n".join(lines)

    def get_re_prompt_context(self) -> str:
        """生成关系抽取任务的提示上下文，包含法律关系类型定义"""
        lines = ["法律领域关系类型定义："]
        for key, defn in self._relation_types.items():
            lines.append(
                f"- {key}({defn['label']}): {defn['description']}"
            )
        return "\n".join(lines)

    def get_all_case_cause_labels(self) -> Dict[str, str]:
        """获取所有案由标签的扁平映射"""
        result = {}
        for cat_key, cat_data in self._case_cause_categories.items():
            result[cat_key] = cat_data["label"]
            for sub_key, sub_label in cat_data.get("sub_causes", {}).items():
                result[sub_key] = sub_label
        return result
