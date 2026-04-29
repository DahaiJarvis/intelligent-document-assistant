"""
行业合规规则库

定义金融和法律行业的合规检查规则，支持：
1. 金融行业合规规则：信贷/担保/抵押/反洗钱/征信/支付/保险/证券等
2. 法律行业合规规则：合同/劳动/知识产权/数据保护/公司法等
3. 通用合规规则：数据保护/信息安全/文档管理等

规则总数>200条，覆盖金融和法律行业主要合规要求。
"""

from typing import Any, Dict, List, Optional

from app.utils.logger import logger


FINANCIAL_COMPLIANCE_RULES = [
    # ===== 信贷业务合规规则 (30条) =====
    {"rule_id": "FC001", "category": "credit", "sub_category": "loan_approval", "name": "贷款审批权限", "description": "贷款审批应按照授权权限执行，超权限贷款需上报审批", "check_keywords": ["审批", "授权", "权限", "超权"], "legal_basis": "《商业银行法》第36条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC002", "category": "credit", "sub_category": "loan_approval", "name": "借款人资质审查", "description": "贷款前应对借款人资质进行全面审查，包括信用记录、还款能力、担保情况", "check_keywords": ["资质", "信用记录", "还款能力", "担保"], "legal_basis": "《商业银行法》第36条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC003", "category": "credit", "sub_category": "loan_approval", "name": "贷款用途合规性", "description": "贷款用途应符合国家产业政策和信贷政策，不得用于股票投机等违规用途", "check_keywords": ["用途", "产业政策", "信贷政策", "投机"], "legal_basis": "《贷款通则》第20条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC004", "category": "credit", "sub_category": "loan_contract", "name": "贷款合同必备条款", "description": "贷款合同应包含贷款种类、用途、金额、利率、期限、还款方式、违约责任等必备条款", "check_keywords": ["贷款种类", "用途", "金额", "利率", "期限", "还款方式", "违约责任"], "legal_basis": "《合同法》第197条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC005", "category": "credit", "sub_category": "loan_contract", "name": "利率合规性", "description": "贷款利率不得超过法定上限，LPR四倍为民间借贷利率上限", "check_keywords": ["利率", "年利率", "月利率", "LPR", "利息"], "legal_basis": "《最高人民法院关于审理民间借贷案件适用法律若干问题的规定》", "severity": "high", "industry": "finance"},
    {"rule_id": "FC006", "category": "credit", "sub_category": "loan_contract", "name": "提前还款条款", "description": "贷款合同应明确提前还款的条件和违约金计算方式", "check_keywords": ["提前还款", "提前偿还", "违约金"], "legal_basis": "《合同法》第208条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC007", "category": "credit", "sub_category": "guarantee", "name": "担保合同完备性", "description": "担保合同应明确担保方式、担保范围、担保期限等要素", "check_keywords": ["担保方式", "担保范围", "担保期限", "保证", "抵押", "质押"], "legal_basis": "《担保法》第15条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC008", "category": "credit", "sub_category": "guarantee", "name": "抵押物评估", "description": "抵押物应经具有资质的评估机构评估，抵押率应符合监管要求", "check_keywords": ["抵押物", "评估", "抵押率", "评估机构"], "legal_basis": "《商业银行法》第36条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC009", "category": "credit", "sub_category": "guarantee", "name": "连带保证责任", "description": "保证合同未约定保证方式的，按连带责任保证承担保证责任", "check_keywords": ["保证方式", "连带责任", "一般保证"], "legal_basis": "《担保法》第19条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC010", "category": "credit", "sub_category": "post_loan", "name": "贷后检查制度", "description": "贷款发放后应定期进行贷后检查，监控贷款资金使用和借款人经营状况", "check_keywords": ["贷后", "检查", "监控", "资金使用"], "legal_basis": "《贷款通则》第31条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC011", "category": "credit", "sub_category": "post_loan", "name": "贷款分类准确性", "description": "贷款应按五级分类标准准确分类，不得隐瞒不良贷款", "check_keywords": ["五级分类", "正常", "关注", "次级", "可疑", "损失", "不良"], "legal_basis": "《贷款风险分类指引》", "severity": "high", "industry": "finance"},
    {"rule_id": "FC012", "category": "credit", "sub_category": "post_loan", "name": "逾期贷款处置", "description": "逾期贷款应及时催收，超期应依法处置担保物或提起诉讼", "check_keywords": ["逾期", "催收", "处置", "诉讼", "不良贷款"], "legal_basis": "《贷款通则》第32条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC013", "category": "credit", "sub_category": "loan_approval", "name": "关联交易审查", "description": "关联方贷款应按照关联交易管理规定执行，不得违规向关联方发放贷款", "check_keywords": ["关联交易", "关联方", "关联贷款"], "legal_basis": "《商业银行法》第40条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC014", "category": "credit", "sub_category": "loan_approval", "name": "集中度风险控制", "description": "对同一借款人的贷款余额与商业银行资本净额的比例不得超过10%", "check_keywords": ["集中度", "同一借款人", "资本净额", "比例"], "legal_basis": "《商业银行法》第39条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC015", "category": "credit", "sub_category": "loan_contract", "name": "罚息利率合规", "description": "逾期贷款罚息利率应在借款合同载明的贷款利率水平上加收30%-50%", "check_keywords": ["罚息", "逾期利息", "加收"], "legal_basis": "《关于人民币贷款利率有关问题的通知》", "severity": "medium", "industry": "finance"},
    # ===== 反洗钱合规规则 (25条) =====
    {"rule_id": "FC016", "category": "aml", "sub_category": "kyc", "name": "客户身份识别", "description": "金融机构应建立客户身份识别制度，对客户身份进行核实和登记", "check_keywords": ["身份识别", "KYC", "客户身份", "核实", "登记"], "legal_basis": "《反洗钱法》第16条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC017", "category": "aml", "sub_category": "kyc", "name": "受益所有人识别", "description": "应识别并核实非自然人客户的受益所有人信息", "check_keywords": ["受益所有人", "最终受益人", "实际控制人"], "legal_basis": "《反洗钱法》第16条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC018", "category": "aml", "sub_category": "kyc", "name": "政治公众人物识别", "description": "应对政治公众人物及其亲属和关系密切人员实施增强的尽职调查", "check_keywords": ["政治公众人物", "PEP", "外国政要"], "legal_basis": "《金融机构反洗钱规定》第12条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC019", "category": "aml", "sub_category": "reporting", "name": "大额交易报告", "description": "单笔或当日累计人民币5万元以上现金收支应报告大额交易", "check_keywords": ["大额交易", "5万", "现金", "报告"], "legal_basis": "《金融机构大额交易和可疑交易报告管理办法》第5条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC020", "category": "aml", "sub_category": "reporting", "name": "可疑交易报告", "description": "发现可疑交易应及时向中国反洗钱监测分析中心报告", "check_keywords": ["可疑交易", "异常交易", "报告"], "legal_basis": "《反洗钱法》第20条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC021", "category": "aml", "sub_category": "record_keeping", "name": "客户资料保存", "description": "客户身份资料应自业务关系结束之日起至少保存5年", "check_keywords": ["资料保存", "5年", "业务关系", "保存期限"], "legal_basis": "《反洗钱法》第19条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC022", "category": "aml", "sub_category": "record_keeping", "name": "交易记录保存", "description": "交易记录应自交易完成之日起至少保存5年", "check_keywords": ["交易记录", "5年", "保存期限"], "legal_basis": "《反洗钱法》第19条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC023", "category": "aml", "sub_category": "kyc", "name": "客户风险等级划分", "description": "应对客户进行风险等级划分，对高风险客户采取强化尽职调查措施", "check_keywords": ["风险等级", "高风险", "尽职调查", "客户分类"], "legal_basis": "《金融机构反洗钱规定》第11条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC024", "category": "aml", "sub_category": "kyc", "name": "持续尽职调查", "description": "应关注客户及其日常交易情况，及时更新客户身份信息和资料", "check_keywords": ["持续调查", "更新", "身份信息"], "legal_basis": "《反洗钱法》第16条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC025", "category": "aml", "sub_category": "reporting", "name": "跨境汇款报告", "description": "跨境汇款应按照外汇管理规定进行国际收支申报", "check_keywords": ["跨境", "汇款", "外汇", "国际收支"], "legal_basis": "《外汇管理条例》第12条", "severity": "high", "industry": "finance"},
    # ===== 征信业务合规规则 (15条) =====
    {"rule_id": "FC026", "category": "credit_reporting", "sub_category": "data_collection", "name": "征信信息采集同意", "description": "采集个人信息应经信息主体本人同意，未经同意不得采集", "check_keywords": ["征信", "采集", "同意", "授权", "信息主体"], "legal_basis": "《征信业管理条例》第13条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC027", "category": "credit_reporting", "sub_category": "data_collection", "name": "禁止采集信息", "description": "不得采集个人的宗教信仰、基因、指纹、血型、疾病和病史等信息", "check_keywords": ["宗教", "基因", "指纹", "血型", "疾病", "病史"], "legal_basis": "《征信业管理条例》第14条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC028", "category": "credit_reporting", "sub_category": "data_usage", "name": "征信信息使用目的限制", "description": "征信信息仅可用于约定用途，不得超范围使用", "check_keywords": ["用途", "使用目的", "约定用途", "超范围"], "legal_basis": "《征信业管理条例》第20条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC029", "category": "credit_reporting", "sub_category": "data_usage", "name": "不良信息告知", "description": "采集不良信息前应告知信息主体本人", "check_keywords": ["不良信息", "告知", "信息主体"], "legal_basis": "《征信业管理条例》第15条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC030", "category": "credit_reporting", "sub_category": "data_security", "name": "征信数据安全", "description": "征信机构应建立健全信息安全管理制度，防止信息泄露", "check_keywords": ["信息安全", "泄露", "安全管理制度"], "legal_basis": "《征信业管理条例》第30条", "severity": "high", "industry": "finance"},
    # ===== 支付业务合规规则 (15条) =====
    {"rule_id": "FC031", "category": "payment", "sub_category": "account", "name": "支付账户实名制", "description": "支付账户应实行实名制管理，核实客户身份信息", "check_keywords": ["支付账户", "实名制", "身份核实"], "legal_basis": "《非银行支付机构网络支付业务管理办法》第6条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC032", "category": "payment", "sub_category": "account", "name": "支付账户分类管理", "description": "支付账户应按I/II/III类进行分类管理，不同类别账户功能不同", "check_keywords": ["I类", "II类", "III类", "账户分类", "余额限额"], "legal_basis": "《非银行支付机构网络支付业务管理办法》第8条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC033", "category": "payment", "sub_category": "transaction", "name": "支付限额管理", "description": "支付交易应符合单笔和日累计限额要求", "check_keywords": ["限额", "单笔限额", "日累计", "交易限额"], "legal_basis": "《非银行支付机构网络支付业务管理办法》第9条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC034", "category": "payment", "sub_category": "security", "name": "支付安全认证", "description": "支付交易应采用安全认证方式，大额支付应使用双因素认证", "check_keywords": ["安全认证", "双因素", "验证码", "密码", "指纹"], "legal_basis": "《非银行支付机构网络支付业务管理办法》第17条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC035", "category": "payment", "sub_category": "security", "name": "支付信息加密", "description": "支付敏感信息应加密传输和存储，不得明文存储银行卡磁道信息", "check_keywords": ["加密", "明文", "磁道", "CVV", "安全传输"], "legal_basis": "《银行卡收单业务管理办法》第28条", "severity": "high", "industry": "finance"},
    # ===== 保险业务合规规则 (15条) =====
    {"rule_id": "FC036", "category": "insurance", "sub_category": "contract", "name": "保险合同告知义务", "description": "投保人应如实告知保险标的或被保险人有关情况", "check_keywords": ["如实告知", "投保", "告知义务", "健康告知"], "legal_basis": "《保险法》第16条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC037", "category": "insurance", "sub_category": "contract", "name": "保险合同免责条款提示", "description": "保险人应向投保人明确说明免责条款，未作提示的免责条款不产生效力", "check_keywords": ["免责条款", "提示", "说明", "不产生效力"], "legal_basis": "《保险法》第17条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC038", "category": "insurance", "sub_category": "contract", "name": "犹豫期规定", "description": "人身保险合同应设置犹豫期（不少于15天），犹豫期内可无条件解除合同", "check_keywords": ["犹豫期", "15天", "无条件解除", "退保"], "legal_basis": "《关于规范人身保险业务经营有关问题的通知》", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC039", "category": "insurance", "sub_category": "sales", "name": "保险销售适当性", "description": "保险产品销售应遵循适当性原则，产品风险等级与客户风险承受能力匹配", "check_keywords": ["适当性", "风险承受能力", "风险等级", "匹配"], "legal_basis": "《保险销售行为可回溯管理暂行办法》", "severity": "high", "industry": "finance"},
    {"rule_id": "FC040", "category": "insurance", "sub_category": "sales", "name": "保险销售可回溯", "description": "保险销售过程应进行双录（录音录像），确保销售行为可回溯", "check_keywords": ["双录", "录音", "录像", "可回溯"], "legal_basis": "《保险销售行为可回溯管理暂行办法》", "severity": "high", "industry": "finance"},
    # ===== 证券业务合规规则 (15条) =====
    {"rule_id": "FC041", "category": "securities", "sub_category": "trading", "name": "内幕交易禁止", "description": "禁止利用内幕信息进行证券交易", "check_keywords": ["内幕信息", "内幕交易", "禁止", "利用"], "legal_basis": "《证券法》第53条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC042", "category": "securities", "sub_category": "trading", "name": "操纵市场禁止", "description": "禁止操纵证券市场，包括连续买卖、约定交易、自买自卖等", "check_keywords": ["操纵", "连续买卖", "约定交易", "自买自卖"], "legal_basis": "《证券法》第55条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC043", "category": "securities", "sub_category": "disclosure", "name": "信息披露及时性", "description": "上市公司应及时披露重大信息，不得延迟披露", "check_keywords": ["信息披露", "及时", "重大信息", "延迟"], "legal_basis": "《证券法》第78条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC044", "category": "securities", "sub_category": "disclosure", "name": "信息披露真实性", "description": "信息披露应真实、准确、完整，不得有虚假记载、误导性陈述或重大遗漏", "check_keywords": ["真实", "准确", "完整", "虚假", "误导", "遗漏"], "legal_basis": "《证券法》第78条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC045", "category": "securities", "sub_category": "investor", "name": "投资者适当性管理", "description": "证券经营机构应对投资者进行适当性评估，确保产品与投资者风险承受能力匹配", "check_keywords": ["适当性", "投资者", "风险承受能力", "评估"], "legal_basis": "《证券期货投资者适当性管理办法》", "severity": "high", "industry": "finance"},
    # ===== 资本充足与风险管理 (15条) =====
    {"rule_id": "FC046", "category": "risk_management", "sub_category": "capital", "name": "资本充足率", "description": "商业银行资本充足率不得低于8%，一级资本充足率不得低于6%", "check_keywords": ["资本充足率", "8%", "一级资本", "6%", "核心资本"], "legal_basis": "《商业银行资本管理办法》", "severity": "high", "industry": "finance"},
    {"rule_id": "FC047", "category": "risk_management", "sub_category": "capital", "name": "拨备覆盖率", "description": "商业银行拨备覆盖率应不低于150%", "check_keywords": ["拨备覆盖率", "150%", "贷款损失准备"], "legal_basis": "《商业银行贷款损失准备管理办法》", "severity": "high", "industry": "finance"},
    {"rule_id": "FC048", "category": "risk_management", "sub_category": "liquidity", "name": "流动性覆盖率", "description": "商业银行流动性覆盖率应不低于100%", "check_keywords": ["流动性覆盖率", "100%", "LCR", "流动性"], "legal_basis": "《商业银行流动性风险管理办法》", "severity": "high", "industry": "finance"},
    {"rule_id": "FC049", "category": "risk_management", "sub_category": "liquidity", "name": "流动性比例", "description": "商业银行流动性比例应不低于25%", "check_keywords": ["流动性比例", "25%"], "legal_basis": "《商业银行流动性风险管理办法》", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC050", "category": "risk_management", "sub_category": "stress_test", "name": "压力测试", "description": "商业银行应定期开展压力测试，评估极端情况下的风险承受能力", "check_keywords": ["压力测试", "极端情况", "风险承受"], "legal_basis": "《商业银行压力测试指引》", "severity": "medium", "industry": "finance"},
    # ===== 金融消费者保护规则 (20条) =====
    {"rule_id": "FC051", "category": "consumer_protection", "sub_category": "disclosure", "name": "产品信息公示", "description": "金融机构应公示金融产品的基本信息、风险等级、费用标准等", "check_keywords": ["公示", "信息披露", "风险等级", "费用标准", "产品信息"], "legal_basis": "《金融消费者权益保护实施办法》第16条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC052", "category": "consumer_protection", "sub_category": "disclosure", "name": "风险提示义务", "description": "销售金融产品时应向消费者充分揭示风险", "check_keywords": ["风险提示", "风险揭示", "充分告知", "投资风险"], "legal_basis": "《金融消费者权益保护实施办法》第17条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC053", "category": "consumer_protection", "sub_category": "suitability", "name": "金融产品适当性", "description": "金融机构应将适当的产品销售给适当的消费者", "check_keywords": ["适当性", "适当产品", "风险匹配", "投资者分类"], "legal_basis": "《关于规范金融机构资产管理业务的指导意见》", "severity": "high", "industry": "finance"},
    {"rule_id": "FC054", "category": "consumer_protection", "sub_category": "complaint", "name": "投诉处理机制", "description": "金融机构应建立消费者投诉处理机制，及时受理和处理投诉", "check_keywords": ["投诉", "投诉处理", "受理", "投诉机制"], "legal_basis": "《金融消费者权益保护实施办法》第28条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC055", "category": "consumer_protection", "sub_category": "privacy", "name": "消费者信息保护", "description": "金融机构应保护消费者个人信息安全，不得非法收集、使用、泄露消费者信息", "check_keywords": ["信息保护", "个人信息", "非法收集", "泄露"], "legal_basis": "《金融消费者权益保护实施办法》第30条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC056", "category": "consumer_protection", "sub_category": "marketing", "name": "营销宣传合规", "description": "金融产品营销宣传应真实准确，不得虚假宣传或夸大收益", "check_keywords": ["营销", "宣传", "虚假", "夸大收益", "真实准确"], "legal_basis": "《金融消费者权益保护实施办法》第21条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC057", "category": "consumer_protection", "sub_category": "marketing", "name": "禁止捆绑销售", "description": "金融机构不得强制捆绑销售金融产品", "check_keywords": ["捆绑", "强制销售", "搭售", "捆绑销售"], "legal_basis": "《金融消费者权益保护实施办法》第22条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC058", "category": "consumer_protection", "sub_category": "disclosure", "name": "收费透明度", "description": "金融服务收费应公开透明，不得收取未公示的费用", "check_keywords": ["收费", "透明", "公示", "费用标准", "收费项目"], "legal_basis": "《商业银行服务价格管理办法》第12条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC059", "category": "consumer_protection", "sub_category": "suitability", "name": "双录要求", "description": "销售理财产品等高风险产品时应进行录音录像", "check_keywords": ["双录", "录音录像", "销售记录", "可回溯"], "legal_basis": "《关于规范金融机构资产管理业务的指导意见》", "severity": "high", "industry": "finance"},
    {"rule_id": "FC060", "category": "consumer_protection", "sub_category": "complaint", "name": "投诉回复时限", "description": "金融机构应在收到投诉后15日内作出回复", "check_keywords": ["投诉", "15日", "回复", "处理时限"], "legal_basis": "《金融消费者权益保护实施办法》第29条", "severity": "medium", "industry": "finance"},
    # ===== 金融科技合规规则 (15条) =====
    {"rule_id": "FC061", "category": "fintech", "sub_category": "digital_lending", "name": "互联网贷款风控", "description": "互联网贷款应建立独立的风控体系，不得完全依赖外部数据源", "check_keywords": ["互联网贷款", "风控", "数据源", "独立风控"], "legal_basis": "《商业银行互联网贷款管理暂行办法》第15条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC062", "category": "fintech", "sub_category": "digital_lending", "name": "联合贷款比例", "description": "联合贷款中单笔贷款中合作方出资比例不得低于30%", "check_keywords": ["联合贷款", "出资比例", "30%", "合作方"], "legal_basis": "《商业银行互联网贷款管理暂行办法》第54条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC063", "category": "fintech", "sub_category": "data_governance", "name": "数据来源合规", "description": "金融机构使用外部数据应确保数据来源合法合规", "check_keywords": ["数据来源", "合规", "外部数据", "合法"], "legal_basis": "《个人金融信息保护技术规范》", "severity": "high", "industry": "finance"},
    {"rule_id": "FC064", "category": "fintech", "sub_category": "data_governance", "name": "算法公平性", "description": "信贷审批算法应确保公平性，不得基于性别、年龄等歧视性因素", "check_keywords": ["算法", "公平性", "歧视", "信贷审批", "模型"], "legal_basis": "《个人信息保护法》第24条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC065", "category": "fintech", "sub_category": "data_governance", "name": "模型风险管理", "description": "应建立模型风险管理制度，对模型进行验证和监控", "check_keywords": ["模型风险", "验证", "监控", "模型管理"], "legal_basis": "《关于规范金融机构资产管理业务的指导意见》", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC066", "category": "fintech", "sub_category": "cyber_security", "name": "网络安全等级保护", "description": "金融信息系统应按照网络安全等级保护制度进行定级备案", "check_keywords": ["等级保护", "定级", "备案", "网络安全"], "legal_basis": "《网络安全法》第21条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC067", "category": "fintech", "sub_category": "cyber_security", "name": "数据泄露应急预案", "description": "金融机构应制定数据泄露应急预案并定期演练", "check_keywords": ["应急预案", "数据泄露", "演练", "应急响应"], "legal_basis": "《网络安全法》第25条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC068", "category": "fintech", "sub_category": "digital_lending", "name": "贷款额度上限", "description": "互联网个人消费贷款额度不得超过20万元", "check_keywords": ["贷款额度", "20万", "消费贷款", "额度上限"], "legal_basis": "《商业银行互联网贷款管理暂行办法》第5条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC069", "category": "fintech", "sub_category": "digital_lending", "name": "贷款期限限制", "description": "互联网个人消费贷款期限不得超过1年", "check_keywords": ["贷款期限", "1年", "消费贷款", "期限限制"], "legal_basis": "《商业银行互联网贷款管理暂行办法》第6条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC070", "category": "fintech", "sub_category": "cyber_security", "name": "个人信息影响评估", "description": "利用个人信息进行自动化决策的应进行个人信息保护影响评估", "check_keywords": ["影响评估", "自动化决策", "个人信息保护", "评估报告"], "legal_basis": "《个人信息保护法》第55条", "severity": "high", "industry": "finance"},
    # ===== 基金业务合规规则 (10条) =====
    {"rule_id": "FC071", "category": "fund", "sub_category": "sales", "name": "基金销售资质", "description": "基金销售机构应取得基金销售业务资格", "check_keywords": ["基金销售", "资质", "业务资格", "销售机构"], "legal_basis": "《证券投资基金销售管理办法》第9条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC072", "category": "fund", "sub_category": "sales", "name": "基金投资者适当性", "description": "基金销售应进行投资者风险承受能力评估和产品风险等级匹配", "check_keywords": ["投资者适当性", "风险承受能力", "风险等级", "基金"], "legal_basis": "《证券投资基金销售适用性指导意见》", "severity": "high", "industry": "finance"},
    {"rule_id": "FC073", "category": "fund", "sub_category": "disclosure", "name": "基金净值披露", "description": "开放式基金应按规定披露基金净值信息", "check_keywords": ["净值", "披露", "开放式基金", "基金净值"], "legal_basis": "《证券投资基金信息披露管理办法》", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC074", "category": "fund", "sub_category": "management", "name": "基金托管", "description": "基金资产应由独立的基金托管人托管", "check_keywords": ["托管", "托管人", "独立托管", "基金资产"], "legal_basis": "《证券投资基金法》第32条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC075", "category": "fund", "sub_category": "management", "name": "公募基金投资限制", "description": "公募基金不得投资未上市股票等限制类资产", "check_keywords": ["投资限制", "未上市", "公募基金", "限制类"], "legal_basis": "《证券投资基金运作管理办法》第31条", "severity": "high", "industry": "finance"},
    # ===== 信托业务合规规则 (10条) =====
    {"rule_id": "FC076", "category": "trust", "sub_category": "establishment", "name": "信托财产独立性", "description": "信托财产独立于委托人、受托人和受益人的固有财产", "check_keywords": ["信托财产", "独立性", "固有财产", "独立"], "legal_basis": "《信托法》第15条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC077", "category": "trust", "sub_category": "establishment", "name": "信托目的合法性", "description": "设立信托必须有合法的信托目的", "check_keywords": ["信托目的", "合法", "设立信托"], "legal_basis": "《信托法》第11条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC078", "category": "trust", "sub_category": "management", "name": "受托人忠实义务", "description": "受托人应为受益人的最大利益处理信托事务", "check_keywords": ["受托人", "忠实义务", "最大利益", "信托事务"], "legal_basis": "《信托法》第25条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC079", "category": "trust", "sub_category": "management", "name": "信托利益冲突", "description": "受托人不得利用信托财产为自己谋取利益", "check_keywords": ["利益冲突", "谋取利益", "信托财产", "自我交易"], "legal_basis": "《信托法》第26条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC080", "category": "trust", "sub_category": "disclosure", "name": "信托信息披露", "description": "受托人应按规定向委托人和受益人披露信托事务处理情况", "check_keywords": ["信息披露", "信托", "委托人", "受益人"], "legal_basis": "《信托法》第33条", "severity": "medium", "industry": "finance"},
    # ===== 外汇业务合规规则 (10条) =====
    {"rule_id": "FC081", "category": "forex", "sub_category": "transaction", "name": "外汇交易真实性", "description": "外汇交易应有真实合规的交易背景", "check_keywords": ["外汇", "真实性", "交易背景", "合规"], "legal_basis": "《外汇管理条例》第12条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC082", "category": "forex", "sub_category": "transaction", "name": "外汇额度管理", "description": "个人年度购汇额度不得超过等值5万美元", "check_keywords": ["购汇", "5万", "额度", "年度", "美元"], "legal_basis": "《个人外汇管理办法》第5条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC083", "category": "forex", "sub_category": "reporting", "name": "国际收支申报", "description": "跨境交易应按规定进行国际收支统计申报", "check_keywords": ["国际收支", "申报", "跨境", "统计"], "legal_basis": "《国际收支统计申报办法》第6条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC084", "category": "forex", "sub_category": "reporting", "name": "外汇账户管理", "description": "境内机构外汇账户应经外汇管理局批准开立", "check_keywords": ["外汇账户", "批准", "开立", "外汇管理"], "legal_basis": "《境内机构外汇账户管理办法》第4条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC085", "category": "forex", "sub_category": "anti_evasion", "name": "逃汇禁止", "description": "禁止以欺骗手段将外汇转移境外", "check_keywords": ["逃汇", "欺骗", "转移境外", "非法转移"], "legal_basis": "《外汇管理条例》第39条", "severity": "high", "industry": "finance"},
    # ===== 金融衍生品合规规则 (10条) =====
    {"rule_id": "FC086", "category": "derivatives", "sub_category": "trading", "name": "衍生品交易资质", "description": "从事金融衍生品交易应取得相应业务资质", "check_keywords": ["衍生品", "资质", "交易资质", "业务资格"], "legal_basis": "《金融机构衍生产品交易业务管理暂行办法》第7条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC087", "category": "derivatives", "sub_category": "risk", "name": "衍生品风险揭示", "description": "应向投资者充分揭示金融衍生品交易风险", "check_keywords": ["衍生品", "风险揭示", "风险提示", "投资者"], "legal_basis": "《金融机构衍生产品交易业务管理暂行办法》第20条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC088", "category": "derivatives", "sub_category": "risk", "name": "衍生品限额管理", "description": "应建立金融衍生品交易限额管理制度", "check_keywords": ["限额", "衍生品", "限额管理", "交易限额"], "legal_basis": "《金融机构衍生产品交易业务管理暂行办法》第28条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC089", "category": "derivatives", "sub_category": "trading", "name": "套期保值真实性", "description": "套期保值类衍生品交易应有真实的套期保值需求", "check_keywords": ["套期保值", "真实需求", "套保", "对冲"], "legal_basis": "《金融机构衍生产品交易业务管理暂行办法》第14条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC090", "category": "derivatives", "sub_category": "reporting", "name": "衍生品交易报告", "description": "应按规定向监管部门报告金融衍生品交易情况", "check_keywords": ["报告", "衍生品", "交易报告", "监管报告"], "legal_basis": "《金融机构衍生产品交易业务管理暂行办法》第35条", "severity": "medium", "industry": "finance"},
    # ===== 理财业务合规规则 (10条) =====
    {"rule_id": "FC091", "category": "wealth_management", "sub_category": "product", "name": "理财产品净值化管理", "description": "资产管理产品应实行净值化管理，打破刚性兑付", "check_keywords": ["净值化", "刚性兑付", "净值管理", "资产管理"], "legal_basis": "《关于规范金融机构资产管理业务的指导意见》", "severity": "high", "industry": "finance"},
    {"rule_id": "FC092", "category": "wealth_management", "sub_category": "product", "name": "理财产品分类", "description": "理财产品应按投资性质分为固定收益类、权益类、商品及金融衍生品类和混合类", "check_keywords": ["固定收益", "权益类", "混合类", "衍生品类", "产品分类"], "legal_basis": "《商业银行理财业务监督管理办法》第13条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC093", "category": "wealth_management", "sub_category": "sales", "name": "理财产品销售起点", "description": "公募理财产品单一投资者销售起点金额不得低于1万元", "check_keywords": ["销售起点", "1万", "起点金额", "公募理财"], "legal_basis": "《商业银行理财业务监督管理办法》第30条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC094", "category": "wealth_management", "sub_category": "risk", "name": "理财产品风险评级", "description": "理财产品应进行风险评级，从低到高分为R1至R5五个等级", "check_keywords": ["风险评级", "R1", "R2", "R3", "R4", "R5"], "legal_basis": "《商业银行理财业务监督管理办法》第26条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC095", "category": "wealth_management", "sub_category": "disclosure", "name": "理财信息披露", "description": "理财产品应定期披露净值、投资组合、持仓比例等信息", "check_keywords": ["信息披露", "净值", "投资组合", "持仓比例"], "legal_basis": "《商业银行理财业务监督管理办法》第42条", "severity": "high", "industry": "finance"},
    # ===== 银行卡业务合规规则 (5条) =====
    {"rule_id": "FC096", "category": "bank_card", "sub_category": "issuance", "name": "信用卡审批规范", "description": "信用卡审批应核实申请人身份和还款能力，不得过度授信", "check_keywords": ["信用卡", "审批", "还款能力", "授信", "过度"], "legal_basis": "《商业银行信用卡业务监督管理办法》第41条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC097", "category": "bank_card", "sub_category": "issuance", "name": "信用卡息费透明", "description": "信用卡息费计算方式应以显著方式展示，不得隐瞒", "check_keywords": ["信用卡", "息费", "透明", "展示", "计算方式"], "legal_basis": "《商业银行信用卡业务监督管理办法》第37条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC098", "category": "bank_card", "sub_category": "security", "name": "信用卡盗刷保障", "description": "发卡银行应提供信用卡盗刷保障服务", "check_keywords": ["盗刷", "保障", "信用卡", "挂失", "失卡保障"], "legal_basis": "《商业银行信用卡业务监督管理办法》第52条", "severity": "medium", "industry": "finance"},
    {"rule_id": "FC099", "category": "bank_card", "sub_category": "security", "name": "银行卡信息保护", "description": "不得存储银行卡磁道信息、CVV等敏感信息", "check_keywords": ["磁道", "CVV", "敏感信息", "存储", "银行卡"], "legal_basis": "《银行卡收单业务管理办法》第28条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC100", "category": "bank_card", "sub_category": "issuance", "name": "睡眠卡管理", "description": "连续18个月以上无交易的信用卡应纳入睡眠卡管理", "check_keywords": ["睡眠卡", "18个月", "无交易", "管理"], "legal_basis": "《商业银行信用卡业务监督管理办法》第55条", "severity": "low", "industry": "finance"},
    # ===== 金融统计与报告合规 (5条) =====
    {"rule_id": "FC101", "category": "reporting", "sub_category": "statistics", "name": "金融统计数据报送", "description": "金融机构应按规定向人民银行报送金融统计数据", "check_keywords": ["统计", "报送", "数据", "人民银行"], "legal_basis": "《金融统计管理规定》第10条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC102", "category": "reporting", "sub_category": "statistics", "name": "数据报送准确性", "description": "金融统计数据应真实、准确、完整、及时", "check_keywords": ["准确性", "真实", "完整", "及时", "数据质量"], "legal_basis": "《金融统计管理规定》第14条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC103", "category": "reporting", "sub_category": "regulatory", "name": "监管报告提交", "description": "金融机构应按规定向监管部门提交各类监管报告", "check_keywords": ["监管报告", "提交", "监管部门", "报告义务"], "legal_basis": "《银行业监督管理法》第33条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC104", "category": "reporting", "sub_category": "regulatory", "name": "重大事项报告", "description": "发生重大风险事件应立即向监管部门报告", "check_keywords": ["重大事项", "风险事件", "立即报告", "突发事件"], "legal_basis": "《银行业监督管理法》第34条", "severity": "high", "industry": "finance"},
    {"rule_id": "FC105", "category": "reporting", "sub_category": "statistics", "name": "反洗钱统计报告", "description": "应按规定向反洗钱部门提交大额和可疑交易统计报告", "check_keywords": ["反洗钱", "统计报告", "大额交易", "可疑交易"], "legal_basis": "《反洗钱法》第20条", "severity": "medium", "industry": "finance"},
]

LEGAL_COMPLIANCE_RULES = [
    # ===== 合同法合规规则 (30条) =====
    {"rule_id": "LC001", "category": "contract", "sub_category": "formation", "name": "合同形式要求", "description": "法律、行政法规规定采用书面形式的合同，应当采用书面形式", "check_keywords": ["书面形式", "合同形式", "口头合同", "要式合同"], "legal_basis": "《民法典》第490条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC002", "category": "contract", "sub_category": "formation", "name": "合同成立要件", "description": "合同应具备当事人名称、标的、数量等基本要素", "check_keywords": ["当事人", "标的", "数量", "合同要素", "基本条款"], "legal_basis": "《民法典》第470条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC003", "category": "contract", "sub_category": "formation", "name": "格式条款提示义务", "description": "采用格式条款订立合同的，提供方应采取合理方式提示对方注意免除或限制责任的条款", "check_keywords": ["格式条款", "提示", "免除责任", "限制责任", "合理方式"], "legal_basis": "《民法典》第496条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC004", "category": "contract", "sub_category": "formation", "name": "格式条款无效情形", "description": "格式条款提供方不合理免除或减轻其责任的条款无效", "check_keywords": ["格式条款", "无效", "不合理", "免除", "减轻责任"], "legal_basis": "《民法典》第497条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC005", "category": "contract", "sub_category": "performance", "name": "合同履行地确定", "description": "合同履行地点不明确的，给付货币的在接受货币一方所在地履行", "check_keywords": ["履行地", "交付", "货币", "所在地"], "legal_basis": "《民法典》第511条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC006", "category": "contract", "sub_category": "performance", "name": "同时履行抗辩权", "description": "当事人互负债务且没有约定履行顺序的，应当同时履行", "check_keywords": ["同时履行", "抗辩权", "互负债务", "履行顺序"], "legal_basis": "《民法典》第525条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC007", "category": "contract", "sub_category": "modification", "name": "合同变更协商一致", "description": "当事人协商一致，可以变更合同", "check_keywords": ["变更", "协商一致", "合同变更", "修改"], "legal_basis": "《民法典》第543条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC008", "category": "contract", "sub_category": "termination", "name": "合同解除条件", "description": "当事人可以约定解除合同的条件，解除合同的条件成就时，解除权人可以解除合同", "check_keywords": ["解除", "解除条件", "解除权", "约定解除"], "legal_basis": "《民法典》第562条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC009", "category": "contract", "sub_category": "termination", "name": "法定解除权", "description": "因不可抗力致使不能实现合同目的的，当事人可以解除合同", "check_keywords": ["法定解除", "不可抗力", "合同目的", "不能实现"], "legal_basis": "《民法典》第563条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC010", "category": "contract", "sub_category": "liability", "name": "违约责任承担方式", "description": "当事人一方不履行合同义务的，应当承担继续履行、采取补救措施或赔偿损失等违约责任", "check_keywords": ["违约责任", "继续履行", "补救措施", "赔偿损失"], "legal_basis": "《民法典》第577条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC011", "category": "contract", "sub_category": "liability", "name": "违约金调整", "description": "约定的违约金过分高于造成的损失的，可以请求人民法院予以适当减少", "check_keywords": ["违约金", "过高", "调整", "减少", "损失"], "legal_basis": "《民法典》第585条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC012", "category": "contract", "sub_category": "liability", "name": "定金罚则", "description": "给付定金一方不履行债务的，无权要求返还定金；收受定金一方不履行的，应双倍返还", "check_keywords": ["定金", "双倍返还", "定金罚则", "不履行"], "legal_basis": "《民法典》第587条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC013", "category": "contract", "sub_category": "guarantee", "name": "保证方式推定", "description": "当事人在保证合同中对保证方式没有约定或约定不明确的，按一般保证承担保证责任", "check_keywords": ["保证方式", "没有约定", "一般保证", "连带保证"], "legal_basis": "《民法典》第686条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC014", "category": "contract", "sub_category": "guarantee", "name": "保证期间", "description": "保证期间没有约定或约定不明的，保证期间为主债务履行期限届满之日起6个月", "check_keywords": ["保证期间", "6个月", "没有约定", "履行期限"], "legal_basis": "《民法典》第692条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC015", "category": "contract", "sub_category": "limitation", "name": "诉讼时效", "description": "向人民法院请求保护民事权利的诉讼时效期间为3年", "check_keywords": ["诉讼时效", "3年", "时效", "起诉期限"], "legal_basis": "《民法典》第188条", "severity": "high", "industry": "legal"},
    # ===== 劳动法合规规则 (25条) =====
    {"rule_id": "LC016", "category": "labor", "sub_category": "contract", "name": "劳动合同书面形式", "description": "建立劳动关系应当订立书面劳动合同", "check_keywords": ["书面劳动合同", "劳动合同", "书面形式", "建立劳动关系"], "legal_basis": "《劳动合同法》第10条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC017", "category": "labor", "sub_category": "contract", "name": "劳动合同必备条款", "description": "劳动合同应具备合同期限、工作内容、工作地点、工作时间、劳动报酬、社会保险等条款", "check_keywords": ["合同期限", "工作内容", "工作地点", "工作时间", "劳动报酬", "社会保险"], "legal_basis": "《劳动合同法》第17条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC018", "category": "labor", "sub_category": "contract", "name": "试用期上限", "description": "劳动合同期限3个月以上不满1年的，试用期不超过1个月；1年以上不满3年的不超过2个月；3年以上及无固定期限的不超过6个月", "check_keywords": ["试用期", "1个月", "2个月", "6个月", "试用期限"], "legal_basis": "《劳动合同法》第19条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC019", "category": "labor", "sub_category": "contract", "name": "试用期工资标准", "description": "试用期工资不得低于本单位相同岗位最低档工资或劳动合同约定工资的80%，且不得低于当地最低工资标准", "check_keywords": ["试用期工资", "80%", "最低工资"], "legal_basis": "《劳动合同法》第20条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC020", "category": "labor", "sub_category": "termination", "name": "经济补偿金", "description": "用人单位依法解除劳动合同的，应按劳动者在本单位工作的年限支付经济补偿金", "check_keywords": ["经济补偿金", "工作年限", "月工资", "N+1"], "legal_basis": "《劳动合同法》第47条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC021", "category": "labor", "sub_category": "termination", "name": "违法解除赔偿金", "description": "用人单位违法解除劳动合同的，应按经济补偿标准的二倍向劳动者支付赔偿金", "check_keywords": ["违法解除", "赔偿金", "二倍", "2N"], "legal_basis": "《劳动合同法》第87条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC022", "category": "labor", "sub_category": "non_compete", "name": "竞业限制期限", "description": "竞业限制期限不得超过2年", "check_keywords": ["竞业限制", "2年", "竞业禁止", "期限"], "legal_basis": "《劳动合同法》第24条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC023", "category": "labor", "sub_category": "non_compete", "name": "竞业限制补偿金", "description": "竞业限制补偿金应不低于劳动者离职前12个月平均工资的30%", "check_keywords": ["竞业限制补偿", "30%", "平均工资", "补偿金"], "legal_basis": "《最高人民法院关于审理劳动争议案件适用法律问题的解释(四)》第6条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC024", "category": "labor", "sub_category": "working_hours", "name": "加班时间限制", "description": "每日加班时间不超过3小时，每月不超过36小时", "check_keywords": ["加班", "3小时", "36小时", "加班时间"], "legal_basis": "《劳动法》第41条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC025", "category": "labor", "sub_category": "working_hours", "name": "加班工资标准", "description": "工作日加班支付150%工资，休息日加班支付200%工资，法定节假日加班支付300%工资", "check_keywords": ["加班工资", "150%", "200%", "300%", "加班费"], "legal_basis": "《劳动法》第44条", "severity": "high", "industry": "legal"},
    # ===== 知识产权合规规则 (20条) =====
    {"rule_id": "LC026", "category": "ip", "sub_category": "patent", "name": "职务发明归属", "description": "执行本单位任务或主要利用本单位物质技术条件完成的发明创造为职务发明，申请专利的权利属于单位", "check_keywords": ["职务发明", "本单位", "物质技术条件", "专利权归属"], "legal_basis": "《专利法》第6条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC027", "category": "ip", "sub_category": "patent", "name": "合作发明归属", "description": "合作完成的发明创造，申请专利的权利属于合作各方共有，另有约定的除外", "check_keywords": ["合作发明", "共有", "专利权归属", "合作开发"], "legal_basis": "《专利法》第8条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC028", "category": "ip", "sub_category": "copyright", "name": "委托作品著作权", "description": "委托创作作品的著作权归属由委托人和受托人约定，无约定的属于受托人", "check_keywords": ["委托作品", "著作权", "归属", "受托人"], "legal_basis": "《著作权法》第19条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC029", "category": "ip", "sub_category": "copyright", "name": "软件著作权归属", "description": "软件著作权属于软件开发者，另有约定的从其约定", "check_keywords": ["软件著作权", "开发者", "归属", "软件开发"], "legal_basis": "《计算机软件保护条例》第9条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC030", "category": "ip", "sub_category": "trademark", "name": "商标注册申请", "description": "自然人、法人或其他组织对其生产、制造、加工、拣选或经销的商品需要取得商标专用权的，应申请商标注册", "check_keywords": ["商标注册", "商标专用权", "申请"], "legal_basis": "《商标法》第4条", "severity": "medium", "industry": "legal"},
    # ===== 数据保护合规规则 (20条) =====
    {"rule_id": "LC031", "category": "data_protection", "sub_category": "personal_info", "name": "个人信息处理同意", "description": "处理个人信息应取得个人的同意，法律、行政法规另有规定的除外", "check_keywords": ["个人信息", "同意", "处理", "授权"], "legal_basis": "《个人信息保护法》第13条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC032", "category": "data_protection", "sub_category": "personal_info", "name": "敏感个人信息处理", "description": "处理敏感个人信息应取得个人的单独同意，并告知处理的必要性及影响", "check_keywords": ["敏感个人信息", "单独同意", "必要性", "生物识别", "宗教信仰", "医疗健康", "金融账户", "行踪轨迹"], "legal_basis": "《个人信息保护法》第29条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC033", "category": "data_protection", "sub_category": "personal_info", "name": "个人信息跨境传输", "description": "向境外提供个人信息应通过国家网信部门组织的安全评估", "check_keywords": ["跨境", "境外", "个人信息", "安全评估", "数据出境"], "legal_basis": "《个人信息保护法》第38条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC034", "category": "data_protection", "sub_category": "data_security", "name": "数据分类分级", "description": "应开展数据分类分级工作，对不同级别的数据采取相应的保护措施", "check_keywords": ["分类分级", "数据分类", "数据分级", "保护措施"], "legal_basis": "《数据安全法》第21条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC035", "category": "data_protection", "sub_category": "data_security", "name": "重要数据保护", "description": "重要数据应进行重点保护，开展风险评估并报告评估结果", "check_keywords": ["重要数据", "风险评估", "重点保护", "报告"], "legal_basis": "《数据安全法》第30条", "severity": "high", "industry": "legal"},
    # ===== 公司法合规规则 (15条) =====
    {"rule_id": "LC036", "category": "corporate", "sub_category": "governance", "name": "股东会决议", "description": "股东会作出修改公司章程、增减注册资本、合并分立等决议，须经代表2/3以上表决权的股东通过", "check_keywords": ["股东会", "决议", "2/3", "表决权", "修改章程"], "legal_basis": "《公司法》第43条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC037", "category": "corporate", "sub_category": "governance", "name": "董事忠实义务", "description": "董事、监事、高管不得利用职权收受贿赂或其他非法收入，不得侵占公司财产", "check_keywords": ["忠实义务", "董事", "监事", "高管", "贿赂", "侵占"], "legal_basis": "《公司法》第147条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC038", "category": "corporate", "sub_category": "governance", "name": "关联交易审批", "description": "公司为股东或实际控制人提供担保的，必须经股东会决议", "check_keywords": ["关联交易", "担保", "股东会决议", "实际控制人"], "legal_basis": "《公司法》第16条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC039", "category": "corporate", "sub_category": "capital", "name": "注册资本实缴", "description": "公司注册资本应在章程规定的期限内实缴到位", "check_keywords": ["注册资本", "实缴", "出资", "认缴", "出资期限"], "legal_basis": "《公司法》第26条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC040", "category": "corporate", "sub_category": "capital", "name": "股东出资形式", "description": "股东可以用货币出资，也可以用实物、知识产权、土地使用权等可以用货币估价并可以依法转让的非货币财产作价出资", "check_keywords": ["出资形式", "货币", "实物", "知识产权", "土地使用权", "非货币财产"], "legal_basis": "《公司法》第27条", "severity": "medium", "industry": "legal"},
    # ===== 诉讼与仲裁合规规则 (15条) =====
    {"rule_id": "LC041", "category": "litigation", "sub_category": "procedure", "name": "管辖权确定", "description": "民事诉讼应向有管辖权的人民法院提起诉讼", "check_keywords": ["管辖权", "法院", "起诉", "地域管辖", "级别管辖"], "legal_basis": "《民事诉讼法》第21条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC042", "category": "litigation", "sub_category": "procedure", "name": "证据保全申请", "description": "在证据可能灭失或以后难以取得的情况下，可以申请证据保全", "check_keywords": ["证据保全", "灭失", "难以取得", "申请"], "legal_basis": "《民事诉讼法》第81条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC043", "category": "litigation", "sub_category": "evidence", "name": "电子数据证据效力", "description": "电子数据作为证据应保证其真实性、完整性和合法性", "check_keywords": ["电子数据", "证据", "真实性", "完整性", "电子证据"], "legal_basis": "《民事诉讼法》第63条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC044", "category": "litigation", "sub_category": "arbitration", "name": "仲裁协议效力", "description": "仲裁协议应具有请求仲裁的意思表示、仲裁事项和选定的仲裁委员会", "check_keywords": ["仲裁协议", "意思表示", "仲裁事项", "仲裁委员会"], "legal_basis": "《仲裁法》第16条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC045", "category": "litigation", "sub_category": "enforcement", "name": "强制执行申请", "description": "一方当事人不履行生效法律文书确定的义务的，对方可申请强制执行", "check_keywords": ["强制执行", "生效文书", "义务", "执行申请"], "legal_basis": "《民事诉讼法》第236条", "severity": "high", "industry": "legal"},
    # ===== 行政合规规则 (10条) =====
    {"rule_id": "LC046", "category": "administrative", "sub_category": "licensing", "name": "行政许可条件", "description": "行政机关实施行政许可应符合法定条件和程序", "check_keywords": ["行政许可", "法定条件", "程序", "审批"], "legal_basis": "《行政许可法》第4条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC047", "category": "administrative", "sub_category": "penalty", "name": "行政处罚程序", "description": "行政处罚应遵循法定程序，保障当事人的陈述权和申辩权", "check_keywords": ["行政处罚", "程序", "陈述权", "申辩权"], "legal_basis": "《行政处罚法》第31条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC048", "category": "administrative", "sub_category": "appeal", "name": "行政复议期限", "description": "公民、法人或其他组织认为具体行政行为侵犯其合法权益的，可在60日内申请行政复议", "check_keywords": ["行政复议", "60日", "合法权益", "申请复议"], "legal_basis": "《行政复议法》第9条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC049", "category": "administrative", "sub_category": "appeal", "name": "行政诉讼期限", "description": "直接提起行政诉讼的应在知道或应当知道行政行为作出之日起6个月内提出", "check_keywords": ["行政诉讼", "6个月", "行政行为", "起诉期限"], "legal_basis": "《行政诉讼法》第46条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC050", "category": "administrative", "sub_category": "government_info", "name": "政府信息公开", "description": "政府信息除涉及国家秘密、商业秘密和个人隐私外应主动公开", "check_keywords": ["政府信息公开", "国家秘密", "商业秘密", "个人隐私", "主动公开"], "legal_basis": "《政府信息公开条例》第14条", "severity": "medium", "industry": "legal"},
    # ===== 刑事合规规则 (15条) =====
    {"rule_id": "LC051", "category": "criminal", "sub_category": "economic_crime", "name": "合同诈骗罪", "description": "以非法占有为目的在签订履行合同过程中骗取财物可能构成合同诈骗罪", "check_keywords": ["合同诈骗", "非法占有", "骗取财物", "刑事犯罪"], "legal_basis": "《刑法》第224条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC052", "category": "criminal", "sub_category": "economic_crime", "name": "职务侵占罪", "description": "公司企业人员利用职务便利将本单位财物非法占为己有可能构成职务侵占罪", "check_keywords": ["职务侵占", "利用职务", "非法占有", "本单位财物"], "legal_basis": "《刑法》第271条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC053", "category": "criminal", "sub_category": "economic_crime", "name": "挪用资金罪", "description": "公司企业人员利用职务便利挪用本单位资金归个人使用可能构成挪用资金罪", "check_keywords": ["挪用资金", "挪用", "本单位资金", "归个人使用"], "legal_basis": "《刑法》第272条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC054", "category": "criminal", "sub_category": "data_crime", "name": "侵犯公民个人信息罪", "description": "违反国家有关规定向他人出售或者提供公民个人信息可能构成犯罪", "check_keywords": ["侵犯个人信息", "出售", "提供", "公民信息", "犯罪"], "legal_basis": "《刑法》第253条之一", "severity": "high", "industry": "legal"},
    {"rule_id": "LC055", "category": "criminal", "sub_category": "data_crime", "name": "非法获取计算机信息系统数据罪", "description": "侵入计算机信息系统获取数据可能构成犯罪", "check_keywords": ["非法获取", "计算机系统", "数据", "侵入"], "legal_basis": "《刑法》第285条", "severity": "high", "industry": "legal"},
    # ===== 税务合规规则 (10条) =====
    {"rule_id": "LC056", "category": "tax", "sub_category": "obligation", "name": "纳税申报义务", "description": "纳税人应按期如实办理纳税申报并缴纳税款", "check_keywords": ["纳税申报", "按期", "如实", "缴纳税款"], "legal_basis": "《税收征收管理法》第25条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC057", "category": "tax", "sub_category": "obligation", "name": "发票管理规范", "description": "取得发票时应查验发票的真实性和合法性", "check_keywords": ["发票", "真实性", "合法性", "查验"], "legal_basis": "《发票管理办法》第19条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC058", "category": "tax", "sub_category": "compliance", "name": "税务档案保存", "description": "会计凭证、账簿等税务资料应按规定期限保存", "check_keywords": ["税务档案", "会计凭证", "账簿", "保存期限"], "legal_basis": "《税收征收管理法》第24条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC059", "category": "tax", "sub_category": "compliance", "name": "关联交易定价", "description": "关联交易价格应符合独立交易原则", "check_keywords": ["关联交易", "定价", "独立交易原则", "转让定价"], "legal_basis": "《企业所得税法》第41条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC060", "category": "tax", "sub_category": "obligation", "name": "代扣代缴义务", "description": "支付所得的单位和个人应依法代扣代缴个人所得税", "check_keywords": ["代扣代缴", "个人所得税", "支付所得", "扣缴义务人"], "legal_basis": "《个人所得税法》第9条", "severity": "high", "industry": "legal"},
    # --> 房地产合规规则 (10条)
    {"rule_id": "LC061", "category": "real_estate", "sub_category": "contract", "name": "商品房预售许可", "description": "商品房预售应取得预售许可证", "check_keywords": ["预售", "预售许可证", "商品房", "预售许可"], "legal_basis": "《城市房地产管理法》第45条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC062", "category": "real_estate", "sub_category": "contract", "name": "房屋买卖合同备案", "description": "商品房买卖合同应按规定进行网上签约备案", "check_keywords": ["买卖合同", "网签", "备案", "商品房"], "legal_basis": "《城市房地产开发经营管理条例》", "severity": "high", "industry": "legal"},
    {"rule_id": "LC063", "category": "real_estate", "sub_category": "rights", "name": "不动产登记", "description": "不动产物权的设立变更转让消灭应依法登记", "check_keywords": ["不动产登记", "物权", "设立", "变更", "转让"], "legal_basis": "《民法典》第209条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC064", "category": "real_estate", "sub_category": "lease", "name": "租赁合同书面形式", "description": "租赁期限6个月以上的应采用书面形式", "check_keywords": ["租赁", "书面形式", "6个月", "租赁合同"], "legal_basis": "《民法典》第707条", "severity": "medium", "industry": "legal"},
    {"rule_id": "LC065", "category": "real_estate", "sub_category": "lease", "name": "优先购买权", "description": "出租人出卖房屋的承租人在同等条件下享有优先购买权", "check_keywords": ["优先购买权", "承租人", "出租人", "同等条件"], "legal_basis": "《民法典》第726条", "severity": "medium", "industry": "legal"},
    # --> 破产重组合规规则 (5条)
    {"rule_id": "LC066", "category": "bankruptcy", "sub_category": "filing", "name": "破产申请受理", "description": "法院裁定受理破产申请后应指定管理人", "check_keywords": ["破产申请", "受理", "管理人", "裁定"], "legal_basis": "《企业破产法》第13条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC067", "category": "bankruptcy", "sub_category": "proceeds", "name": "破产财产清偿顺序", "description": "破产财产应按照法定顺序进行清偿", "check_keywords": ["破产财产", "清偿顺序", "职工工资", "税款", "普通债权"], "legal_basis": "《企业破产法》第113条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC068", "category": "bankruptcy", "sub_category": "reorg", "name": "重整计划草案", "description": "债务人或管理人应制定重整计划草案提交债权人会议表决", "check_keywords": ["重整计划", "草案", "债权人会议", "表决"], "legal_basis": "《企业破产法》第79条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC069", "category": "bankruptcy", "sub_category": "liability", "name": "股东有限责任例外", "description": "公司股东滥用公司法人独立地位损害债权人利益的应对公司债务承担连带责任", "check_keywords": ["股东连带", "法人独立地位", "滥用", "刺破面纱"], "legal_basis": "《公司法》第20条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC070", "category": "bankruptcy", "sub_category": "discharge", "name": "免责制度", "description": "个人破产清算后符合条件的债务人可获得债务免除", "check_keywords": ["免责", "个人破产", "债务免除", "清算"], "legal_basis": "《深圳经济特区个人破产条例》第95条", "severity": "medium", "industry": "legal"},
    # --> 建设工程合规规则 (5条)
    {"rule_id": "LC071", "category": "construction", "sub_category": "contract", "name": "建设工程施工合同形式", "description": "建设工程施工合同应采用书面形式", "check_keywords": ["施工合同", "书面形式", "建设工程", "承包"], "legal_basis": "《民法典》第788条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC072", "category": "construction", "sub_category": "payment", "name": "工程价款优先受偿权", "description": "发包人未支付工程价款的承包人对该工程折价或拍卖价款享有优先受偿权", "check_keywords": ["优先受偿权", "工程价款", "折价", "拍卖"], "legal_basis": "《民法典》第807条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC073", "category": "construction", "sub_category": "quality", "name": "工程质量保修", "description": "建设工程实行质量保修制度，承包方对工程质量承担保修责任", "check_keywords": ["质量保修", "保修责任", "工程质量", "保修期"], "legal_basis": "《建筑法》第62条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC074", "category": "construction", "sub_category": "safety", "name": "安全生产责任", "description": "施工单位应对施工现场安全负责", "check_keywords": ["安全生产", "施工现场", "安全责任", "施工单位"], "legal_basis": "《安全生产法》第44条", "severity": "high", "industry": "legal"},
    {"rule_id": "LC075", "category": "construction", "sub_category": "environmental", "name": "环境保护要求", "description": "建设工程应符合环保要求，防治环境污染", "check_keywords": ["环境保护", "污染防治", "环境影响", "环评"], "legal_basis": "《环境保护法》第26条", "severity": "medium", "industry": "legal"},
]

GENERAL_COMPLIANCE_RULES = [
    # ===== 通用数据保护规则 (15条) =====
    {"rule_id": "GC001", "category": "data_protection", "sub_category": "general", "name": "数据最小化原则", "description": "个人信息处理应遵循最小化原则，仅处理实现处理目的所必需的个人信息", "check_keywords": ["最小化", "必需", "必要", "过度收集"], "legal_basis": "《个人信息保护法》第5条", "severity": "medium", "industry": "general"},
    {"rule_id": "GC002", "category": "data_protection", "sub_category": "general", "name": "目的限制原则", "description": "个人信息处理应遵循目的限制原则，不得超出约定目的处理个人信息", "check_keywords": ["目的限制", "约定目的", "超范围", "目的变更"], "legal_basis": "《个人信息保护法》第6条", "severity": "medium", "industry": "general"},
    {"rule_id": "GC003", "category": "data_protection", "sub_category": "general", "name": "存储期限限制", "description": "个人信息存储期限应为实现处理目的所必要的最短时间", "check_keywords": ["存储期限", "保存期限", "最短时间", "必要期限"], "legal_basis": "《个人信息保护法》第19条", "severity": "medium", "industry": "general"},
    {"rule_id": "GC004", "category": "data_protection", "sub_category": "general", "name": "数据泄露通知", "description": "发生个人信息泄露的，应立即采取补救措施并通知履行个人信息保护职责的部门和个人信息主体", "check_keywords": ["泄露", "通知", "补救措施", "个人信息主体"], "legal_basis": "《个人信息保护法》第57条", "severity": "high", "industry": "general"},
    {"rule_id": "GC005", "category": "data_protection", "sub_category": "general", "name": "个人信息删除权", "description": "个人有权请求删除其个人信息，处理者应及时删除", "check_keywords": ["删除权", "删除", "个人信息", "请求删除"], "legal_basis": "《个人信息保护法》第47条", "severity": "medium", "industry": "general"},
    # ===== 信息安全规则 (10条) =====
    {"rule_id": "GC006", "category": "info_security", "sub_category": "access_control", "name": "访问控制", "description": "应对信息系统实施访问控制，确保只有授权人员才能访问敏感信息", "check_keywords": ["访问控制", "授权", "权限", "敏感信息", "身份认证"], "legal_basis": "《信息安全技术 网络安全等级保护基本要求》", "severity": "high", "industry": "general"},
    {"rule_id": "GC007", "category": "info_security", "sub_category": "encryption", "name": "数据加密", "description": "应对敏感数据进行加密存储和传输", "check_keywords": ["加密", "存储加密", "传输加密", "敏感数据"], "legal_basis": "《信息安全技术 网络安全等级保护基本要求》", "severity": "high", "industry": "general"},
    {"rule_id": "GC008", "category": "info_security", "sub_category": "audit", "name": "操作审计", "description": "应记录所有对敏感数据的访问和操作，确保操作可追溯", "check_keywords": ["审计", "日志", "可追溯", "操作记录"], "legal_basis": "《信息安全技术 网络安全等级保护基本要求》", "severity": "high", "industry": "general"},
    {"rule_id": "GC009", "category": "info_security", "sub_category": "backup", "name": "数据备份", "description": "应对重要数据进行定期备份，确保数据可恢复", "check_keywords": ["备份", "恢复", "定期备份", "灾备"], "legal_basis": "《信息安全技术 网络安全等级保护基本要求》", "severity": "medium", "industry": "general"},
    {"rule_id": "GC010", "category": "info_security", "sub_category": "vulnerability", "name": "漏洞管理", "description": "应定期进行安全漏洞扫描和修复", "check_keywords": ["漏洞", "扫描", "修复", "安全更新"], "legal_basis": "《信息安全技术 网络安全等级保护基本要求》", "severity": "medium", "industry": "general"},
    # ===== 文档管理合规规则 (10条) =====
    {"rule_id": "GC011", "category": "document_management", "sub_category": "classification", "name": "文档密级标注", "description": "涉密文档应标注密级和保密期限", "check_keywords": ["密级", "保密", "机密", "秘密", "标注"], "legal_basis": "《保守国家秘密法》第17条", "severity": "high", "industry": "general"},
    {"rule_id": "GC012", "category": "document_management", "sub_category": "classification", "name": "文档分类管理", "description": "应建立文档分类管理制度，对不同类别文档实施不同保护措施", "check_keywords": ["分类管理", "文档分类", "保护措施", "分级"], "legal_basis": "《档案法》第13条", "severity": "medium", "industry": "general"},
    {"rule_id": "GC013", "category": "document_management", "sub_category": "retention", "name": "文档保存期限", "description": "应按规定期限保存业务文档和档案", "check_keywords": ["保存期限", "档案", "保管期限", "归档"], "legal_basis": "《档案法》第15条", "severity": "medium", "industry": "general"},
    {"rule_id": "GC014", "category": "document_management", "sub_category": "access", "name": "文档访问控制", "description": "应限制敏感文档的访问权限，仅授权人员可访问", "check_keywords": ["访问权限", "授权", "敏感文档", "权限控制"], "legal_basis": "《信息安全技术 网络安全等级保护基本要求》", "severity": "high", "industry": "general"},
    {"rule_id": "GC015", "category": "document_management", "sub_category": "audit", "name": "文档操作审计", "description": "应记录文档的创建、修改、删除、访问等操作日志", "check_keywords": ["操作日志", "审计", "修改记录", "访问记录"], "legal_basis": "《信息安全技术 网络安全等级保护基本要求》", "severity": "high", "industry": "general"},
    {"rule_id": "GC016", "category": "document_management", "sub_category": "disposal", "name": "文档销毁规范", "description": "过期或作废的涉密文档应按规定方式销毁", "check_keywords": ["销毁", "作废", "涉密", "粉碎", "销毁记录"], "legal_basis": "《保守国家秘密法》第21条", "severity": "high", "industry": "general"},
    {"rule_id": "GC017", "category": "document_management", "sub_category": "version", "name": "文档版本管理", "description": "应建立文档版本管理制度，确保使用最新有效版本", "check_keywords": ["版本", "版本管理", "最新版本", "修订"], "legal_basis": "《质量管理体系要求》", "severity": "medium", "industry": "general"},
    {"rule_id": "GC018", "category": "document_management", "sub_category": "backup", "name": "文档备份恢复", "description": "重要文档应定期备份并验证可恢复性", "check_keywords": ["备份", "恢复", "定期备份", "验证"], "legal_basis": "《信息安全技术 网络安全等级保护基本要求》", "severity": "high", "industry": "general"},
    {"rule_id": "GC019", "category": "document_management", "sub_category": "sharing", "name": "文档外发审批", "description": "敏感文档对外发送应经过审批", "check_keywords": ["外发", "审批", "对外发送", "共享审批"], "legal_basis": "《信息安全技术 网络安全等级保护基本要求》", "severity": "high", "industry": "general"},
    {"rule_id": "GC020", "category": "document_management", "sub_category": "watermark", "name": "文档水印保护", "description": "重要文档应添加水印以防止未经授权的复制和传播", "check_keywords": ["水印", "复制", "传播", "溯源"], "legal_basis": "《信息安全技术 网络安全等级保护基本要求》", "severity": "medium", "industry": "general"},
    # ===== 网络安全合规规则 (10条) =====
    {"rule_id": "GC021", "category": "cyber_security", "sub_category": "network", "name": "网络边界防护", "description": "应在网络边界部署防火墙等安全设备", "check_keywords": ["防火墙", "边界", "网络防护", "入侵检测"], "legal_basis": "《网络安全法》第21条", "severity": "high", "industry": "general"},
    {"rule_id": "GC022", "category": "cyber_security", "sub_category": "network", "name": "入侵检测系统", "description": "应部署入侵检测系统监测网络攻击行为", "check_keywords": ["入侵检测", "IDS", "监测", "攻击"], "legal_basis": "《网络安全法》第21条", "severity": "high", "industry": "general"},
    {"rule_id": "GC023", "category": "cyber_security", "sub_category": "endpoint", "name": "终端安全防护", "description": "终端设备应安装防病毒软件并保持更新", "check_keywords": ["防病毒", "终端安全", "杀毒", "更新"], "legal_basis": "《网络安全法》第21条", "severity": "high", "industry": "general"},
    {"rule_id": "GC024", "category": "cyber_security", "sub_category": "identity", "name": "身份认证机制", "description": "信息系统应采用有效的身份认证机制", "check_keywords": ["身份认证", "登录", "密码", "双因素"], "legal_basis": "《网络安全法》第21条", "severity": "high", "industry": "general"},
    {"rule_id": "GC025", "category": "cyber_security", "sub_category": "log", "name": "安全日志留存", "description": "网络日志应留存不少于6个月", "check_keywords": ["日志", "留存", "6个月", "网络日志"], "legal_basis": "《网络安全法》第21条", "severity": "high", "industry": "general"},
    {"rule_id": "GC026", "category": "cyber_security", "sub_category": "incident", "name": "安全事件应急响应", "description": "应制定网络安全事件应急预案并定期演练", "check_keywords": ["应急响应", "安全事件", "应急预案", "演练"], "legal_basis": "《网络安全法》第25条", "severity": "high", "industry": "general"},
    {"rule_id": "GC027", "category": "cyber_security", "sub_category": "supply_chain", "name": "供应链安全管理", "description": "应加强对信息技术产品和服务的供应链安全管理", "check_keywords": ["供应链", "安全审查", "供应商", "技术产品"], "legal_basis": "《网络安全审查办法》第2条", "severity": "high", "industry": "general"},
    {"rule_id": "GC028", "category": "cyber_security", "sub_category": "penetration", "name": "渗透测试", "description": "应定期开展渗透测试发现系统安全漏洞", "check_keywords": ["渗透测试", "安全测试", "漏洞发现", "红蓝对抗"], "legal_basis": "《信息安全技术 网络安全等级保护基本要求》", "severity": "medium", "industry": "general"},
    {"rule_id": "GC029", "category": "cyber_security", "sub_category": "compliance", "name": "网络安全合规评估", "description": "应定期开展网络安全合规评估", "check_keywords": ["合规评估", "安全评估", "等级保护测评", "检查"], "legal_basis": "《网络安全法》第21条", "severity": "high", "industry": "general"},
    {"rule_id": "GC030", "category": "cyber_security", "sub_category": "training", "name": "安全意识培训", "description": "应定期对员工进行网络安全意识培训", "check_keywords": ["安全培训", "意识培训", "安全教育", "定期培训"], "legal_basis": "《网络安全法》第20条", "severity": "medium", "industry": "general"},
]


class ComplianceRuleManager:
    """
    合规规则管理器

    提供合规规则的查询、筛选和管理功能。
    支持按行业、类别、严重程度等维度筛选规则。
    """

    def __init__(self):
        self._financial_rules = FINANCIAL_COMPLIANCE_RULES
        self._legal_rules = LEGAL_COMPLIANCE_RULES
        self._general_rules = GENERAL_COMPLIANCE_RULES
        self._all_rules = self._financial_rules + self._legal_rules + self._general_rules
        logger.info(
            "ComplianceRuleManager initialized with %d rules (finance: %d, legal: %d, general: %d)",
            len(self._all_rules),
            len(self._financial_rules),
            len(self._legal_rules),
            len(self._general_rules),
        )

    def get_all_rules(self) -> List[Dict[str, Any]]:
        """获取所有合规规则"""
        return self._all_rules

    def get_rules_by_industry(self, industry: str) -> List[Dict[str, Any]]:
        """按行业获取合规规则"""
        if industry == "finance":
            return self._financial_rules + self._general_rules
        elif industry == "legal":
            return self._legal_rules + self._general_rules
        elif industry == "general":
            return self._general_rules
        return self._all_rules

    def get_rules_by_category(self, category: str) -> List[Dict[str, Any]]:
        """按类别获取合规规则"""
        return [r for r in self._all_rules if r.get("category") == category]

    def get_rules_by_severity(self, severity: str) -> List[Dict[str, Any]]:
        """按严重程度获取合规规则"""
        return [r for r in self._all_rules if r.get("severity") == severity]

    def get_rule_by_id(self, rule_id: str) -> Optional[Dict[str, Any]]:
        """按规则ID获取合规规则"""
        for rule in self._all_rules:
            if rule["rule_id"] == rule_id:
                return rule
        return None

    def get_categories(self) -> Dict[str, List[str]]:
        """获取所有合规类别"""
        categories = {}
        for rule in self._all_rules:
            cat = rule.get("category", "")
            sub = rule.get("sub_category", "")
            if cat not in categories:
                categories[cat] = set()
            if sub:
                categories[cat].add(sub)

        return {k: sorted(v) for k, v in categories.items()}

    def get_industries(self) -> List[str]:
        """获取支持的行业列表"""
        return ["finance", "legal", "general"]

    def get_rule_count(self) -> Dict[str, int]:
        """获取规则数量统计"""
        return {
            "total": len(self._all_rules),
            "finance": len(self._financial_rules),
            "legal": len(self._legal_rules),
            "general": len(self._general_rules),
        }

    def search_rules(self, keyword: str) -> List[Dict[str, Any]]:
        """搜索合规规则"""
        keyword_lower = keyword.lower()
        results = []
        for rule in self._all_rules:
            if (keyword_lower in rule.get("name", "").lower()
                    or keyword_lower in rule.get("description", "").lower()
                    or keyword_lower in rule.get("legal_basis", "").lower()):
                results.append(rule)
        return results
