"""
金融行业本体定义

定义金融领域核心概念、实体类型、关系类型和合同类型体系，
为金融合同风险审查、财报解析、征信报告结构化提供领域知识支撑。

核心设计理念：
1. 本体驱动：以本体约束LLM输出，确保实体/关系识别的行业一致性
2. 规则可配：风险条款规则库支持热更新，无需重启服务
3. 三层架构：本体层(概念定义) + 规则层(确定性逻辑) + 推理层(LLM模糊判断)

覆盖范围：
- 10+合同类型：信贷/担保/抵押/保证/质押/融资租赁/保理/承兑/信用证/银团贷款
- 三大报表：资产负债表/利润表/现金流量表
- 征信报告：个人征信/企业征信
"""

from typing import Any, Dict, List, Optional
from app.utils.logger import logger


FINANCIAL_ENTITY_TYPES = {
    "financial_organization": {
        "label": "金融机构",
        "description": "银行、信托、证券、保险、基金等金融持牌机构",
        "examples": ["中国工商银行", "招商证券", "中国人寿", "华夏基金"],
    },
    "enterprise": {
        "label": "企业",
        "description": "非金融类企业法人，包括有限公司、股份公司等",
        "examples": ["华为技术有限公司", "阿里巴巴集团控股有限公司"],
    },
    "person": {
        "label": "自然人",
        "description": "个人，包括法定代表人、股东、担保人等角色",
        "examples": ["张三", "李四"],
    },
    "contract": {
        "label": "合同/协议",
        "description": "金融合同、协议等法律文书",
        "examples": ["流动资金借款合同", "最高额保证合同", "抵押合同"],
    },
    "financial_product": {
        "label": "金融产品",
        "description": "贷款、理财、保险等金融产品",
        "examples": ["流动资金贷款", "固定资产贷款", "信用证"],
    },
    "collateral": {
        "label": "担保物/抵押物",
        "description": "用于担保的资产，包括不动产、动产、权利等",
        "examples": ["房产", "土地使用权", "应收账款", "股权"],
    },
    "financial_indicator": {
        "label": "财务指标",
        "description": "财务报表中的关键指标",
        "examples": ["营业收入", "净利润", "资产负债率", "流动比率"],
    },
    "amount": {
        "label": "金额",
        "description": "合同金额、贷款金额、担保金额等",
        "examples": ["1000万元", "5000万元人民币"],
    },
    "rate": {
        "label": "利率/费率",
        "description": "贷款利率、手续费率、保证金比例等",
        "examples": ["年利率4.35%", "LPR加100基点", "保证金比例10%"],
    },
    "date": {
        "label": "日期/期限",
        "description": "合同期限、还款日期、有效期等时间相关实体",
        "examples": ["2024年1月1日", "3年", "12个月"],
    },
    "credit_rating": {
        "label": "信用等级",
        "description": "主体信用评级、债项评级",
        "examples": ["AAA", "AA+", "BBB"],
    },
    "legal_basis": {
        "label": "法律依据",
        "description": "法律法规、监管规定等",
        "examples": ["《中华人民共和国民法典》", "《商业银行法》", "银保监发[2021]15号"],
    },
}

FINANCIAL_RELATION_TYPES = {
    "lends_to": {
        "label": "贷款给",
        "description": "金融机构向借款人发放贷款",
        "source_types": ["financial_organization"],
        "target_types": ["enterprise", "person"],
    },
    "guarantees_for": {
        "label": "担保",
        "description": "担保人为借款人提供担保",
        "source_types": ["enterprise", "person", "financial_organization"],
        "target_types": ["enterprise", "person"],
    },
    "mortgages": {
        "label": "抵押",
        "description": "抵押人以其财产为债务提供抵押担保",
        "source_types": ["enterprise", "person"],
        "target_types": ["collateral"],
    },
    "pledges": {
        "label": "质押",
        "description": "出质人以其财产权利为债务提供质押担保",
        "source_types": ["enterprise", "person"],
        "target_types": ["collateral"],
    },
    "signs": {
        "label": "签署",
        "description": "当事人签署合同/协议",
        "source_types": ["enterprise", "person", "financial_organization"],
        "target_types": ["contract"],
    },
    "owns": {
        "label": "拥有",
        "description": "主体拥有某项资产",
        "source_types": ["enterprise", "person"],
        "target_types": ["collateral"],
    },
    "controls": {
        "label": "控制",
        "description": "主体对另一主体的控制关系（如控股）",
        "source_types": ["enterprise", "person"],
        "target_types": ["enterprise"],
    },
    "supervises": {
        "label": "监管",
        "description": "监管机构对金融机构的监管关系",
        "source_types": ["financial_organization"],
        "target_types": ["financial_organization", "enterprise"],
    },
    "has_indicator": {
        "label": "具有指标",
        "description": "企业拥有某项财务指标",
        "source_types": ["enterprise"],
        "target_types": ["financial_indicator"],
    },
    "rates": {
        "label": "评级",
        "description": "评级机构对主体的信用评级",
        "source_types": ["financial_organization"],
        "target_types": ["enterprise", "credit_rating"],
    },
}

CONTRACT_TYPES = {
    "loan_contract": {
        "label": "借款合同",
        "description": "金融机构与借款人签订的贷款合同",
        "sub_types": {
            "working_capital_loan": "流动资金贷款合同",
            "fixed_asset_loan": "固定资产贷款合同",
            "project_loan": "项目贷款合同",
            "syndicated_loan": "银团贷款合同",
        },
        "key_clauses": [
            "借款金额", "借款用途", "借款期限", "借款利率",
            "还款方式", "担保方式", "违约责任", "提前还款",
            "贷款展期", "合同变更", "争议解决",
        ],
    },
    "guarantee_contract": {
        "label": "保证合同",
        "description": "保证人为借款人债务提供保证担保的合同",
        "sub_types": {
            "general_guarantee": "一般保证合同",
            "joint_guarantee": "连带责任保证合同",
            "max_guarantee": "最高额保证合同",
        },
        "key_clauses": [
            "保证方式", "保证范围", "保证期间", "保证金额",
            "主债权确定", "独立担保条款", "违约责任",
        ],
    },
    "mortgage_contract": {
        "label": "抵押合同",
        "description": "抵押人以其财产为债务提供抵押担保的合同",
        "sub_types": {
            "real_estate_mortgage": "房产抵押合同",
            "land_mortgage": "土地使用权抵押合同",
            "equipment_mortgage": "设备抵押合同",
        },
        "key_clauses": [
            "抵押物描述", "抵押物评估价值", "抵押率", "抵押登记",
            "抵押物保管", "抵押物处置", "抵押权实现",
        ],
    },
    "pledge_contract": {
        "label": "质押合同",
        "description": "出质人以其财产权利为债务提供质押担保的合同",
        "sub_types": {
            "equity_pledge": "股权质押合同",
            "receivables_pledge": "应收账款质押合同",
            "deposit_pledge": "存单质押合同",
            "ip_pledge": "知识产权质押合同",
        },
        "key_clauses": [
            "质押物描述", "质押物价值", "质押登记", "质押物保管",
            "质押权实现", "质物返还",
        ],
    },
    "guarantee_letter": {
        "label": "保函",
        "description": "银行应申请人请求向受益人开立的书面信用担保",
        "sub_types": {
            "payment_guarantee": "付款保函",
            "performance_guarantee": "履约保函",
            "tender_guarantee": "投标保函",
            "advance_payment_guarantee": "预付款保函",
        },
        "key_clauses": [
            "担保金额", "担保期限", "索赔条件", "担保责任",
            "保函生效", "保函失效",
        ],
    },
    "lc_contract": {
        "label": "信用证",
        "description": "银行开立的信用证及相关协议",
        "sub_types": {
            "import_lc": "进口信用证",
            "export_lc": "出口信用证",
            "domestic_lc": "国内信用证",
        },
        "key_clauses": [
            "信用证金额", "信用证类型", "付款期限", "交单期限",
            "单据要求", "信用证有效期",
        ],
    },
    "factoring_contract": {
        "label": "保理合同",
        "description": "保理商与债权人签订的应收账款转让及融资合同",
        "sub_types": {
            "with_recourse_factoring": "有追索权保理",
            "without_recourse_factoring": "无追索权保理",
        },
        "key_clauses": [
            "应收账款描述", "保理融资金额", "保理融资利率",
            "回购条款", "反转让条款", "账款催收",
        ],
    },
    "leasing_contract": {
        "label": "融资租赁合同",
        "description": "出租人与承租人签订的融资租赁合同",
        "sub_types": {
            "direct_leasing": "直接租赁合同",
            "sale_leaseback": "售后回租合同",
        },
        "key_clauses": [
            "租赁物描述", "租赁本金", "租赁利率", "租赁期限",
            "租金支付方式", "留购价格", "违约责任",
        ],
    },
    "acceptance_bill": {
        "label": "承兑协议",
        "description": "银行承兑汇票相关协议",
        "sub_types": {
            "bank_acceptance": "银行承兑协议",
            "commercial_acceptance": "商业承兑协议",
        },
        "key_clauses": [
            "承兑金额", "保证金比例", "承兑期限", "手续费率",
            "垫款利率", "担保方式",
        ],
    },
    "entrust_loan_contract": {
        "label": "委托贷款合同",
        "description": "委托人委托银行向借款人发放贷款的合同",
        "sub_types": {
            "general_entrust_loan": "一般委托贷款",
        },
        "key_clauses": [
            "委托贷款金额", "委托贷款用途", "委托贷款利率",
            "手续费", "风险承担", "受托银行职责",
        ],
    },
}

RISK_CATEGORIES = {
    "high_risk_clause": {
        "label": "高风险条款",
        "level": "high",
        "color": "#F56C6C",
        "description": "对己方明显不利或存在重大法律风险的条款",
    },
    "medium_risk_clause": {
        "label": "中风险条款",
        "level": "medium",
        "color": "#E6A23C",
        "description": "存在一定风险但可协商的条款",
    },
    "low_risk_clause": {
        "label": "低风险条款",
        "level": "low",
        "color": "#67C23A",
        "description": "风险较低，需关注但无需紧急处理",
    },
    "missing_clause": {
        "label": "缺失条款",
        "level": "medium",
        "color": "#909399",
        "description": "该类合同应包含但缺失的重要条款",
    },
    "ambiguous_clause": {
        "label": "模糊条款",
        "level": "medium",
        "color": "#409EFF",
        "description": "表述模糊，可能产生歧义的条款",
    },
}

RISK_RULES = [
    {
        "rule_id": "R001",
        "name": "违约责任不对等",
        "category": "high_risk_clause",
        "contract_types": ["loan_contract", "guarantee_contract", "leasing_contract"],
        "pattern_keywords": ["违约", "违约金", "赔偿", "罚息", "滞纳金"],
        "description": "合同中仅约定一方违约责任，或双方违约责任明显不对等",
        "check_logic": "检查违约责任条款是否仅约束借款人/担保人，而未约束贷款人/债权人",
        "legal_basis": "《民法典》第497条：格式条款提供方不合理免除或减轻其责任的，该条款无效",
    },
    {
        "rule_id": "R002",
        "name": "利率超限风险",
        "category": "high_risk_clause",
        "contract_types": ["loan_contract", "factoring_contract", "leasing_contract"],
        "pattern_keywords": ["利率", "LPR", "年利率", "月利率", "综合成本", "费率"],
        "description": "贷款利率或综合融资成本超过法律保护上限",
        "check_logic": "检查约定利率是否超过LPR四倍（民间借贷）或监管规定上限（金融机构）",
        "legal_basis": "最高人民法院关于审理民间借贷案件的司法解释；银保监会关于规范商业银行理财业务投资的指导意见",
    },
    {
        "rule_id": "R003",
        "name": "担保范围过宽",
        "category": "medium_risk_clause",
        "contract_types": ["guarantee_contract", "mortgage_contract", "pledge_contract"],
        "pattern_keywords": ["担保范围", "保证范围", "担保责任", "全部债务"],
        "description": "担保范围超出主债权范围，可能加重担保人责任",
        "check_logic": "检查担保范围是否包含主债权及利息、违约金、损害赔偿金、实现债权的费用等全部内容",
        "legal_basis": "《民法典》第389条：担保物权的担保范围包括主债权及其利息、违约金、损害赔偿金、保管担保财产和实现担保物权的费用",
    },
    {
        "rule_id": "R004",
        "name": "保证期间约定不当",
        "category": "medium_risk_clause",
        "contract_types": ["guarantee_contract"],
        "pattern_keywords": ["保证期间", "保证期限", "保证责任期间"],
        "description": "保证期间约定过长或未约定，影响保证人权益",
        "check_logic": "检查保证期间是否超过主债务履行期限届满之日起三年，或未约定保证期间",
        "legal_basis": "《民法典》第692条：保证期间没有约定或约定不明的，保证期间为主债务履行期限届满之日起六个月",
    },
    {
        "rule_id": "R005",
        "name": "提前到期条款滥用",
        "category": "high_risk_clause",
        "contract_types": ["loan_contract"],
        "pattern_keywords": ["提前到期", "加速到期", "宣布贷款提前到期", "立即到期"],
        "description": "贷款人可单方面宣布贷款提前到期的条件过于宽泛",
        "check_logic": "检查提前到期触发条件是否过于宽泛（如借款人任何违约行为均可触发）",
        "legal_basis": "《民法典》第673条：借款人未按照约定的借款用途使用借款的，贷款人可以停止发放借款、提前收回借款或解除合同",
    },
    {
        "rule_id": "R006",
        "name": "交叉违约条款",
        "category": "high_risk_clause",
        "contract_types": ["loan_contract", "guarantee_contract"],
        "pattern_keywords": ["交叉违约", "其他债务", "任何违约", "其他合同"],
        "description": "交叉违约条款可能导致债务连锁到期",
        "check_logic": "检查是否存在交叉违约条款，即借款人在其他合同项下违约也构成本合同违约",
        "legal_basis": "交叉违约条款为合同自由约定内容，但需关注其对债务人的连锁影响",
    },
    {
        "rule_id": "R007",
        "name": "抵押物评估价值虚高",
        "category": "medium_risk_clause",
        "contract_types": ["mortgage_contract"],
        "pattern_keywords": ["评估价值", "抵押率", "抵押物价值", "评估报告"],
        "description": "抵押物评估价值明显高于市场价值，抵押率偏低",
        "check_logic": "检查抵押率是否低于通常水平（房产一般不超过70%，土地不超过60%）",
        "legal_basis": "银保监会《商业银行押品管理指引》",
    },
    {
        "rule_id": "R008",
        "name": "管辖约定不利",
        "category": "medium_risk_clause",
        "contract_types": ["loan_contract", "guarantee_contract", "mortgage_contract", "pledge_contract"],
        "pattern_keywords": ["管辖", "诉讼", "仲裁", "法院", "争议解决"],
        "description": "争议解决方式或管辖法院约定对己方不利",
        "check_logic": "检查是否约定在对方所在地法院管辖，或仲裁条款对己方不利",
        "legal_basis": "《民事诉讼法》第35条：合同或其他财产权益纠纷的当事人可以书面协议选择被告住所地、合同履行地、合同签订地、原告住所地、标的物所在地等与争议有实际联系的地点的人民法院管辖",
    },
    {
        "rule_id": "R009",
        "name": "单方变更权条款",
        "category": "high_risk_clause",
        "contract_types": ["loan_contract"],
        "pattern_keywords": ["单方变更", "有权调整", "无需通知", "自行调整"],
        "description": "贷款人享有单方变更合同条款的权利，借款人无协商余地",
        "check_logic": "检查是否存在贷款人可单方调整利率、期限等核心条款的约定",
        "legal_basis": "《民法典》第497条：格式条款提供方不合理免除或减轻其责任的，该条款无效",
    },
    {
        "rule_id": "R010",
        "name": "保密条款缺失",
        "category": "missing_clause",
        "contract_types": ["loan_contract", "factoring_contract", "leasing_contract"],
        "pattern_keywords": ["保密", "商业秘密", "信息安全"],
        "description": "合同缺少保密条款，可能导致商业秘密泄露",
        "check_logic": "检查合同是否包含保密条款，约定双方对合同内容及履行过程中知悉的商业秘密的保密义务",
        "legal_basis": "《民法典》第501条：当事人在订立合同过程中知悉的商业秘密或其他应当保密的信息，无论合同是否成立，不得泄露或不正当使用",
    },
    {
        "rule_id": "R011",
        "name": "独立担保条款",
        "category": "high_risk_clause",
        "contract_types": ["guarantee_contract"],
        "pattern_keywords": ["独立担保", "独立保证", "不可撤销", "无条件"],
        "description": "独立担保条款可能被认定为无效",
        "check_logic": "检查是否存在独立担保条款，即担保合同效力独立于主合同的约定",
        "legal_basis": "最高人民法院《关于适用<中华人民共和国民法典>有关担保制度的解释》第2条：当事人在担保合同中约定担保合同的效力独立于主合同，或者约定担保人对主合同无效的法律后果承担担保责任，该有关担保独立性的约定无效",
    },
    {
        "rule_id": "R012",
        "name": "质押物处置限制",
        "category": "medium_risk_clause",
        "contract_types": ["pledge_contract"],
        "pattern_keywords": ["处置", "转让", "质押物", "质物"],
        "description": "质押物处置条件过于严格，影响质权实现",
        "check_logic": "检查质押物处置条款是否约定了合理的实现条件和程序",
        "legal_basis": "《民法典》第436条：债务人不履行到期债务或者发生当事人约定的实现质权的情形，质权人可以与出质人协议以质押财产折价，也可以就拍卖、变卖该质押财产所得的价款优先受偿",
    },
    {
        "rule_id": "R013",
        "name": "展期条件苛刻",
        "category": "medium_risk_clause",
        "contract_types": ["loan_contract"],
        "pattern_keywords": ["展期", "续贷", "延期", "贷款展期"],
        "description": "贷款展期条件过于苛刻，借款人难以满足",
        "check_logic": "检查展期条款是否约定了不合理的条件（如需全部担保人同意、额外担保等）",
        "legal_basis": "《贷款通则》第32条：借款人不能按期归还贷款的，应当在贷款到期日之前向贷款人申请贷款展期",
    },
    {
        "rule_id": "R014",
        "name": "扣款授权过宽",
        "category": "high_risk_clause",
        "contract_types": ["loan_contract", "credit_card_contract"],
        "pattern_keywords": ["扣款", "扣划", "授权扣款", "自动扣款"],
        "description": "授权贷款人从任意账户扣款，可能侵害借款人合法权益",
        "check_logic": "检查扣款授权是否限定在特定账户，还是授权从借款人所有账户扣款",
        "legal_basis": "《商业银行法》第29条：商业银行办理个人储蓄存款业务，应当遵循存款自愿、取款自由的原则",
    },
    {
        "rule_id": "R015",
        "name": "合同解除条件不对等",
        "category": "medium_risk_clause",
        "contract_types": ["loan_contract", "leasing_contract", "factoring_contract"],
        "pattern_keywords": ["解除", "终止", "解除合同", "终止合同"],
        "description": "合同解除权仅约定一方享有，双方解除权不对等",
        "check_logic": "检查合同解除条款是否仅赋予一方解除权",
        "legal_basis": "《民法典》第563条：有下列情形之一的，当事人可以解除合同",
    },
]

FINANCIAL_STATEMENT_FIELDS = {
    "balance_sheet": {
        "label": "资产负债表",
        "fields": {
            "total_assets": {"label": "资产总计", "type": "amount", "required": True},
            "total_current_assets": {"label": "流动资产合计", "type": "amount", "required": True},
            "cash_and_equivalents": {"label": "货币资金", "type": "amount", "required": True},
            "accounts_receivable": {"label": "应收账款", "type": "amount", "required": True},
            "inventory": {"label": "存货", "type": "amount", "required": True},
            "fixed_assets": {"label": "固定资产", "type": "amount", "required": True},
            "intangible_assets": {"label": "无形资产", "type": "amount", "required": False},
            "total_liabilities": {"label": "负债合计", "type": "amount", "required": True},
            "total_current_liabilities": {"label": "流动负债合计", "type": "amount", "required": True},
            "short_term_loans": {"label": "短期借款", "type": "amount", "required": True},
            "long_term_loans": {"label": "长期借款", "type": "amount", "required": True},
            "accounts_payable": {"label": "应付账款", "type": "amount", "required": True},
            "total_equity": {"label": "所有者权益合计", "type": "amount", "required": True},
            "paid_in_capital": {"label": "实收资本", "type": "amount", "required": True},
            "retained_earnings": {"label": "未分配利润", "type": "amount", "required": True},
        },
    },
    "income_statement": {
        "label": "利润表",
        "fields": {
            "operating_revenue": {"label": "营业收入", "type": "amount", "required": True},
            "operating_cost": {"label": "营业成本", "type": "amount", "required": True},
            "gross_profit": {"label": "毛利润", "type": "amount", "required": True},
            "selling_expenses": {"label": "销售费用", "type": "amount", "required": False},
            "admin_expenses": {"label": "管理费用", "type": "amount", "required": False},
            "financial_expenses": {"label": "财务费用", "type": "amount", "required": True},
            "operating_profit": {"label": "营业利润", "type": "amount", "required": True},
            "total_profit": {"label": "利润总额", "type": "amount", "required": True},
            "income_tax": {"label": "所得税费用", "type": "amount", "required": True},
            "net_profit": {"label": "净利润", "type": "amount", "required": True},
            "eps": {"label": "每股收益", "type": "ratio", "required": False},
        },
    },
    "cash_flow_statement": {
        "label": "现金流量表",
        "fields": {
            "operating_cash_flow": {"label": "经营活动现金流量净额", "type": "amount", "required": True},
            "investing_cash_flow": {"label": "投资活动现金流量净额", "type": "amount", "required": True},
            "financing_cash_flow": {"label": "筹资活动现金流量净额", "type": "amount", "required": True},
            "cash_increase": {"label": "现金及等价物净增加额", "type": "amount", "required": True},
            "cash_beginning": {"label": "期初现金及等价物余额", "type": "amount", "required": True},
            "cash_ending": {"label": "期末现金及等价物余额", "type": "amount", "required": True},
        },
    },
}

FINANCIAL_RATIOS = {
    "solvency": {
        "label": "偿债能力",
        "ratios": {
            "asset_liability_ratio": {
                "label": "资产负债率",
                "formula": "total_liabilities / total_assets",
                "unit": "%",
                "normal_range": [40, 70],
                "warning_threshold": 70,
                "risk_level": {"<40": "low", "40-70": "normal", ">70": "high"},
            },
            "current_ratio": {
                "label": "流动比率",
                "formula": "total_current_assets / total_current_liabilities",
                "unit": "",
                "normal_range": [1.5, 2.5],
                "warning_threshold": 1.5,
                "risk_level": {"<1": "high", "1-1.5": "medium", "1.5-2.5": "normal", ">2.5": "low"},
            },
            "quick_ratio": {
                "label": "速动比率",
                "formula": "(total_current_assets - inventory) / total_current_liabilities",
                "unit": "",
                "normal_range": [1.0, 1.5],
                "warning_threshold": 1.0,
                "risk_level": {"<0.5": "high", "0.5-1.0": "medium", "1.0-1.5": "normal", ">1.5": "low"},
            },
        },
    },
    "profitability": {
        "label": "盈利能力",
        "ratios": {
            "gross_margin": {
                "label": "毛利率",
                "formula": "gross_profit / operating_revenue",
                "unit": "%",
                "normal_range": [15, 60],
                "warning_threshold": 15,
                "risk_level": {"<10": "high", "10-15": "medium", "15-60": "normal", ">60": "attention"},
            },
            "net_margin": {
                "label": "净利率",
                "formula": "net_profit / operating_revenue",
                "unit": "%",
                "normal_range": [5, 30],
                "warning_threshold": 5,
                "risk_level": {"<0": "high", "0-5": "medium", "5-30": "normal", ">30": "attention"},
            },
            "roe": {
                "label": "净资产收益率",
                "formula": "net_profit / total_equity",
                "unit": "%",
                "normal_range": [8, 25],
                "warning_threshold": 8,
                "risk_level": {"<0": "high", "0-8": "medium", "8-25": "normal", ">25": "attention"},
            },
        },
    },
    "operational": {
        "label": "运营能力",
        "ratios": {
            "receivable_turnover": {
                "label": "应收账款周转率",
                "formula": "operating_revenue / accounts_receivable",
                "unit": "次",
                "normal_range": [6, 12],
                "warning_threshold": 4,
                "risk_level": {"<4": "high", "4-6": "medium", "6-12": "normal", ">12": "low"},
            },
        },
    },
}

CREDIT_REPORT_FIELDS = {
    "personal_credit": {
        "label": "个人征信报告",
        "sections": {
            "basic_info": {
                "label": "基本信息",
                "fields": {
                    "name": {"label": "姓名", "type": "text", "required": True},
                    "id_number": {"label": "证件号码", "type": "id_number", "required": True},
                    "gender": {"label": "性别", "type": "text", "required": False},
                    "birth_date": {"label": "出生日期", "type": "date", "required": False},
                    "marital_status": {"label": "婚姻状况", "type": "text", "required": False},
                },
            },
            "loan_summary": {
                "label": "贷款汇总",
                "fields": {
                    "total_loan_accounts": {"label": "贷款账户数", "type": "integer", "required": True},
                    "total_loan_amount": {"label": "贷款合同总额", "type": "amount", "required": True},
                    "outstanding_loan_balance": {"label": "贷款未结清余额", "type": "amount", "required": True},
                    "overdue_loan_count": {"label": "逾期贷款笔数", "type": "integer", "required": True},
                    "max_overdue_amount": {"label": "最大逾期金额", "type": "amount", "required": False},
                },
            },
            "credit_card_summary": {
                "label": "信用卡汇总",
                "fields": {
                    "total_card_accounts": {"label": "信用卡账户数", "type": "integer", "required": True},
                    "total_credit_limit": {"label": "授信总额", "type": "amount", "required": True},
                    "used_credit_limit": {"label": "已用额度", "type": "amount", "required": True},
                    "overdue_card_count": {"label": "逾期信用卡数", "type": "integer", "required": True},
                },
            },
            "inquiry_summary": {
                "label": "查询记录汇总",
                "fields": {
                    "recent_inquiry_count": {"label": "近1个月查询次数", "type": "integer", "required": False},
                    "recent_3m_inquiry_count": {"label": "近3个月查询次数", "type": "integer", "required": False},
                },
            },
            "public_record": {
                "label": "公共记录",
                "fields": {
                    "has_enforcement": {"label": "是否有强制执行记录", "type": "boolean", "required": True},
                    "has_tax_arrears": {"label": "是否有欠税记录", "type": "boolean", "required": True},
                    "has_civil_judgment": {"label": "是否有民事判决记录", "type": "boolean", "required": True},
                },
            },
        },
    },
    "enterprise_credit": {
        "label": "企业征信报告",
        "sections": {
            "basic_info": {
                "label": "基本信息",
                "fields": {
                    "company_name": {"label": "企业名称", "type": "text", "required": True},
                    "unified_social_code": {"label": "统一社会信用代码", "type": "text", "required": True},
                    "legal_representative": {"label": "法定代表人", "type": "text", "required": True},
                    "registered_capital": {"label": "注册资本", "type": "amount", "required": True},
                    "established_date": {"label": "成立日期", "type": "date", "required": True},
                    "business_status": {"label": "经营状态", "type": "text", "required": True},
                },
            },
            "loan_summary": {
                "label": "贷款汇总",
                "fields": {
                    "total_loan_accounts": {"label": "贷款账户数", "type": "integer", "required": True},
                    "total_loan_amount": {"label": "贷款合同总额", "type": "amount", "required": True},
                    "outstanding_loan_balance": {"label": "未结清余额", "type": "amount", "required": True},
                    "overdue_loan_count": {"label": "逾期贷款笔数", "type": "integer", "required": True},
                    "non_performing_loan_count": {"label": "不良贷款笔数", "type": "integer", "required": True},
                },
            },
            "guarantee_summary": {
                "label": "担保汇总",
                "fields": {
                    "total_guarantee_count": {"label": "担保笔数", "type": "integer", "required": True},
                    "total_guarantee_amount": {"label": "担保金额合计", "type": "amount", "required": True},
                    "outstanding_guarantee_balance": {"label": "担保余额合计", "type": "amount", "required": True},
                },
            },
            "credit_rating": {
                "label": "信用评级",
                "fields": {
                    "external_rating": {"label": "外部评级", "type": "text", "required": False},
                    "internal_rating": {"label": "内部评级", "type": "text", "required": False},
                    "rating_date": {"label": "评级日期", "type": "date", "required": False},
                },
            },
        },
    },
}


class FinancialOntology:
    """
    金融行业本体管理器

    提供金融领域本体查询、实体类型校验、关系类型校验等功能，
    为LLM NER/RE提供本体约束，为规则引擎提供领域知识。
    """

    def __init__(self):
        self._entity_types = FINANCIAL_ENTITY_TYPES
        self._relation_types = FINANCIAL_RELATION_TYPES
        self._contract_types = CONTRACT_TYPES
        self._risk_categories = RISK_CATEGORIES
        self._risk_rules = RISK_RULES
        self._statement_fields = FINANCIAL_STATEMENT_FIELDS
        self._financial_ratios = FINANCIAL_RATIOS
        self._credit_report_fields = CREDIT_REPORT_FIELDS

    def get_entity_types(self) -> Dict[str, Any]:
        """获取金融实体类型体系"""
        return self._entity_types

    def get_relation_types(self) -> Dict[str, Any]:
        """获取金融关系类型体系"""
        return self._relation_types

    def get_contract_types(self) -> Dict[str, Any]:
        """获取合同类型体系"""
        return self._contract_types

    def get_risk_categories(self) -> Dict[str, Any]:
        """获取风险类别定义"""
        return self._risk_categories

    def get_risk_rules(self, contract_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        获取风险条款规则

        Args:
            contract_type: 合同类型，为None时返回全部规则

        Returns:
            风险规则列表
        """
        if contract_type is None:
            return self._risk_rules
        return [r for r in self._risk_rules if contract_type in r.get("contract_types", [])]

    def get_statement_fields(self, statement_type: Optional[str] = None) -> Dict[str, Any]:
        """
        获取财务报表字段定义

        Args:
            statement_type: 报表类型(balance_sheet/income_statement/cash_flow_statement)

        Returns:
            报表字段定义
        """
        if statement_type is None:
            return self._statement_fields
        return self._statement_fields.get(statement_type, {})

    def get_financial_ratios(self, category: Optional[str] = None) -> Dict[str, Any]:
        """
        获取财务比率定义

        Args:
            category: 比率类别(solvency/profitability/operational)

        Returns:
            财务比率定义
        """
        if category is None:
            return self._financial_ratios
        return self._financial_ratios.get(category, {})

    def get_credit_report_fields(self, report_type: Optional[str] = None) -> Dict[str, Any]:
        """
        获取征信报告字段定义

        Args:
            report_type: 报告类型(personal_credit/enterprise_credit)

        Returns:
            征信报告字段定义
        """
        if report_type is None:
            return self._credit_report_fields
        return self._credit_report_fields.get(report_type, {})

    def validate_entity_type(self, entity_type: str) -> bool:
        """校验实体类型是否在金融本体中定义"""
        return entity_type in self._entity_types

    def validate_relation_type(self, relation_type: str) -> bool:
        """校验关系类型是否在金融本体中定义"""
        return relation_type in self._relation_types

    def get_ner_prompt_context(self) -> str:
        """
        生成NER Prompt中的本体约束上下文

        为LLM NER提供金融领域实体类型定义，约束LLM输出。
        """
        lines = ["金融领域实体类型定义："]
        for type_key, type_def in self._entity_types.items():
            examples = "、".join(type_def["examples"][:3])
            lines.append(f"- {type_key}({type_def['label']}): {type_def['description']}，例如：{examples}")
        return "\n".join(lines)

    def get_re_prompt_context(self) -> str:
        """
        生成RE Prompt中的关系类型约束上下文

        为LLM关系抽取提供金融领域关系类型定义，约束LLM输出。
        """
        lines = ["金融领域关系类型定义："]
        for rel_key, rel_def in self._relation_types.items():
            lines.append(f"- {rel_key}({rel_def['label']}): {rel_def['description']}")
        return "\n".join(lines)

    def classify_contract_type(self, text: str) -> Dict[str, Any]:
        """
        基于关键词匹配对合同文本进行类型分类

        Args:
            text: 合同文本

        Returns:
            分类结果，包含contract_type, sub_type, confidence
        """
        text_lower = text.lower()
        type_keywords = {
            "loan_contract": ["借款合同", "贷款合同", "贷款协议", "借款协议", "流动资金贷款", "固定资产贷款", "项目贷款", "银团贷款"],
            "guarantee_contract": ["保证合同", "担保合同", "保证协议", "连带责任保证", "一般保证", "最高额保证"],
            "mortgage_contract": ["抵押合同", "抵押协议", "房产抵押", "土地抵押", "设备抵押"],
            "pledge_contract": ["质押合同", "质押协议", "股权质押", "应收账款质押", "存单质押"],
            "guarantee_letter": ["保函", "付款保函", "履约保函", "投标保函", "预付款保函"],
            "lc_contract": ["信用证", "进口信用证", "出口信用证", "国内信用证"],
            "factoring_contract": ["保理合同", "保理协议", "有追索权保理", "无追索权保理"],
            "leasing_contract": ["融资租赁合同", "租赁合同", "售后回租", "直接租赁"],
            "acceptance_bill": ["承兑协议", "承兑汇票", "银行承兑", "商业承兑"],
            "entrust_loan_contract": ["委托贷款合同", "委托贷款协议"],
        }

        best_type = None
        best_score = 0
        matched_keywords = []

        for contract_type, keywords in type_keywords.items():
            score = sum(1 for kw in keywords if kw in text_lower)
            if score > best_score:
                best_score = score
                best_type = contract_type
                matched_keywords = [kw for kw in keywords if kw in text_lower]

        if best_type is None or best_score == 0:
            return {
                "contract_type": "unknown",
                "sub_type": None,
                "confidence": 0.0,
                "matched_keywords": [],
            }

        confidence = min(best_score / len(type_keywords[best_type]), 1.0)

        sub_type = None
        contract_def = self._contract_types.get(best_type, {})
        sub_types = contract_def.get("sub_types", {})
        for sub_key, sub_label in sub_types.items():
            if sub_label in text_lower or sub_key in text_lower:
                sub_type = sub_key
                break

        return {
            "contract_type": best_type,
            "sub_type": sub_type,
            "confidence": round(confidence, 2),
            "matched_keywords": matched_keywords,
        }

    def get_contract_key_clauses(self, contract_type: str) -> List[str]:
        """
        获取指定合同类型的关键条款列表

        用于检测合同中是否缺失重要条款。
        """
        contract_def = self._contract_types.get(contract_type, {})
        return contract_def.get("key_clauses", [])

    def get_all_contract_type_labels(self) -> Dict[str, str]:
        """获取所有合同类型的标签映射"""
        result = {}
        for type_key, type_def in self._contract_types.items():
            result[type_key] = type_def["label"]
            for sub_key, sub_label in type_def.get("sub_types", {}).items():
                result[sub_key] = sub_label
        return result
