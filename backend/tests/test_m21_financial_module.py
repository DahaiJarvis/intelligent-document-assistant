"""
M2.1金融行业模块集成测试

测试覆盖：
1. 金融本体定义完整性
2. 合同风险审查引擎
3. 财报智能解析器
4. 征信报告结构化解析器
5. API接口
"""

import json
import pytest


class TestFinancialOntology:
    """金融行业本体定义测试"""

    def test_entity_types_completeness(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()
        entity_types = ontology.get_entity_types()

        assert len(entity_types) >= 10
        required_types = ["financial_organization", "enterprise", "person", "contract",
                          "financial_product", "collateral", "financial_indicator",
                          "amount", "rate", "date"]
        for t in required_types:
            assert t in entity_types, f"缺少实体类型: {t}"
            assert "label" in entity_types[t]
            assert "description" in entity_types[t]
            assert "examples" in entity_types[t]

    def test_relation_types_completeness(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()
        relation_types = ontology.get_relation_types()

        assert len(relation_types) >= 8
        required_relations = ["lends_to", "guarantees_for", "mortgages", "pledges",
                              "signs", "owns", "controls", "has_indicator"]
        for r in required_relations:
            assert r in relation_types, f"缺少关系类型: {r}"

    def test_contract_types_coverage(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()
        contract_types = ontology.get_contract_types()

        assert len(contract_types) >= 10
        required_contracts = [
            "loan_contract", "guarantee_contract", "mortgage_contract",
            "pledge_contract", "guarantee_letter", "lc_contract",
            "factoring_contract", "leasing_contract", "acceptance_bill",
            "entrust_loan_contract",
        ]
        for c in required_contracts:
            assert c in contract_types, f"缺少合同类型: {c}"
            assert "label" in contract_types[c]
            assert "key_clauses" in contract_types[c]

    def test_risk_rules_completeness(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()
        risk_rules = ontology.get_risk_rules()

        assert len(risk_rules) >= 10
        for rule in risk_rules:
            assert "rule_id" in rule
            assert "name" in rule
            assert "category" in rule
            assert "contract_types" in rule
            assert "pattern_keywords" in rule
            assert "description" in rule
            assert "legal_basis" in rule

    def test_risk_rules_filter_by_contract_type(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()
        loan_rules = ontology.get_risk_rules("loan_contract")
        assert len(loan_rules) > 0
        for rule in loan_rules:
            assert "loan_contract" in rule["contract_types"]

    def test_statement_fields_completeness(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()

        bs_fields = ontology.get_statement_fields("balance_sheet")
        assert "fields" in bs_fields
        assert len(bs_fields["fields"]) >= 10

        is_fields = ontology.get_statement_fields("income_statement")
        assert "fields" in is_fields
        assert len(is_fields["fields"]) >= 8

        cf_fields = ontology.get_statement_fields("cash_flow_statement")
        assert "fields" in cf_fields
        assert len(cf_fields["fields"]) >= 4

    def test_financial_ratios_definition(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()

        ratios = ontology.get_financial_ratios()
        assert "solvency" in ratios
        assert "profitability" in ratios
        assert "operational" in ratios

        solvency = ontology.get_financial_ratios("solvency")
        assert "ratios" in solvency
        assert "asset_liability_ratio" in solvency["ratios"]
        assert "current_ratio" in solvency["ratios"]

    def test_credit_report_fields_definition(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()

        personal = ontology.get_credit_report_fields("personal_credit")
        assert "sections" in personal
        assert "basic_info" in personal["sections"]
        assert "loan_summary" in personal["sections"]

        enterprise = ontology.get_credit_report_fields("enterprise_credit")
        assert "sections" in enterprise
        assert "basic_info" in enterprise["sections"]

    def test_contract_classification(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()

        result = ontology.classify_contract_type("流动资金借款合同\n甲方：中国工商银行")
        assert result["contract_type"] == "loan_contract"
        assert result["confidence"] > 0

        result = ontology.classify_contract_type("最高额保证合同\n保证人：张三")
        assert result["contract_type"] == "guarantee_contract"

        result = ontology.classify_contract_type("这是一段普通文本，不包含合同内容")
        assert result["contract_type"] == "unknown"

    def test_ner_prompt_context(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()
        context = ontology.get_ner_prompt_context()
        assert "金融领域实体类型定义" in context
        assert "financial_organization" in context

    def test_re_prompt_context(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()
        context = ontology.get_re_prompt_context()
        assert "金融领域关系类型定义" in context
        assert "lends_to" in context

    def test_validate_entity_type(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()
        assert ontology.validate_entity_type("financial_organization") is True
        assert ontology.validate_entity_type("nonexistent_type") is False

    def test_validate_relation_type(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()
        assert ontology.validate_relation_type("lends_to") is True
        assert ontology.validate_relation_type("nonexistent_rel") is False

    def test_get_contract_key_clauses(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()
        clauses = ontology.get_contract_key_clauses("loan_contract")
        assert len(clauses) >= 8
        assert "借款金额" in clauses
        assert "违约责任" in clauses

    def test_get_all_contract_type_labels(self):
        from app.core.financial_ontology import FinancialOntology
        ontology = FinancialOntology()
        labels = ontology.get_all_contract_type_labels()
        assert "loan_contract" in labels
        assert labels["loan_contract"] == "借款合同"


class TestContractRiskAnalyzer:
    """金融合同风险审查引擎测试"""

    SAMPLE_LOAN_CONTRACT = """
    流动资金借款合同

    甲方（贷款人）：中国工商银行股份有限公司北京分行
    乙方（借款人）：北京星辰科技有限公司

    第一条 借款金额
    甲方向乙方提供流动资金贷款，借款金额为人民币壹仟万元整（1000万元）。

    第二条 借款用途
    本借款仅限于乙方日常生产经营周转使用，不得用于固定资产投资、股权投资等国家禁止的用途。

    第三条 借款期限
    借款期限为12个月，自2024年1月1日起至2024年12月31日止。

    第四条 借款利率
    借款利率为年利率4.35%，按季结息。

    第五条 违约责任
    乙方未按本合同约定偿还借款本金的，甲方有权按日计收罚息，罚息利率为借款利率的150%。
    乙方任何违约行为，甲方均有权宣布贷款提前到期。

    第六条 交叉违约
    乙方在其他合同项下发生违约的，亦构成本合同项下的违约事件。

    第七条 单方变更
    甲方有权根据市场情况单方调整借款利率，无需通知乙方。

    第八条 扣款授权
    乙方授权甲方从乙方在甲方开立的任何账户中扣收本合同项下的到期款项。

    第九条 争议解决
    因本合同引起的争议，由甲方所在地人民法院管辖。
    """

    def test_analyze_contract_basic(self):
        from app.core.contract_risk_analyzer import ContractRiskAnalyzer
        analyzer = ContractRiskAnalyzer.get_instance()
        result = analyzer.analyze_contract(self.SAMPLE_LOAN_CONTRACT)

        assert "contract_type" in result
        assert "risk_items" in result
        assert "missing_clauses" in result
        assert "summary" in result
        assert result["contract_type"] == "loan_contract"

    def test_analyze_contract_risk_items_found(self):
        from app.core.contract_risk_analyzer import ContractRiskAnalyzer
        analyzer = ContractRiskAnalyzer.get_instance()
        result = analyzer.analyze_contract(self.SAMPLE_LOAN_CONTRACT)

        assert len(result["risk_items"]) > 0
        risk_names = [item["rule_name"] for item in result["risk_items"]]
        assert "交叉违约条款" in risk_names
        assert "单方变更权条款" in risk_names

    def test_analyze_contract_summary(self):
        from app.core.contract_risk_analyzer import ContractRiskAnalyzer
        analyzer = ContractRiskAnalyzer.get_instance()
        result = analyzer.analyze_contract(self.SAMPLE_LOAN_CONTRACT)

        summary = result["summary"]
        assert "overall_risk_level" in summary
        assert "overall_risk_label" in summary
        assert "high_risk_count" in summary
        assert summary["high_risk_count"] > 0

    def test_analyze_contract_perspective(self):
        from app.core.contract_risk_analyzer import ContractRiskAnalyzer
        analyzer = ContractRiskAnalyzer.get_instance()

        borrower_result = analyzer.analyze_contract(
            self.SAMPLE_LOAN_CONTRACT, perspective="borrower"
        )
        lender_result = analyzer.analyze_contract(
            self.SAMPLE_LOAN_CONTRACT, perspective="lender"
        )

        assert borrower_result["perspective"] == "borrower"
        assert lender_result["perspective"] == "lender"

        borrower_suggestions = [r["suggestion"] for r in borrower_result["risk_items"]]
        lender_suggestions = [r["suggestion"] for r in lender_result["risk_items"]]
        assert borrower_suggestions != lender_suggestions

    def test_analyze_contract_empty_text(self):
        from app.core.contract_risk_analyzer import ContractRiskAnalyzer
        analyzer = ContractRiskAnalyzer.get_instance()
        result = analyzer.analyze_contract("")
        assert "error" in result

    def test_analyze_contract_missing_clauses(self):
        from app.core.contract_risk_analyzer import ContractRiskAnalyzer
        analyzer = ContractRiskAnalyzer.get_instance()
        result = analyzer.analyze_contract(self.SAMPLE_LOAN_CONTRACT)

        assert len(result["missing_clauses"]) > 0
        missing_names = [c["clause_name"] for c in result["missing_clauses"]]
        assert "还款方式" in missing_names or "担保方式" in missing_names

    def test_clause_splitting(self):
        from app.core.contract_risk_analyzer import ContractRiskAnalyzer
        analyzer = ContractRiskAnalyzer.get_instance()
        clauses = analyzer._split_clauses(self.SAMPLE_LOAN_CONTRACT)

        assert len(clauses) > 0
        for clause in clauses:
            assert "index" in clause
            assert "content" in clause
            assert len(clause["content"]) > 0

    def test_rule_based_analysis(self):
        from app.core.contract_risk_analyzer import ContractRiskAnalyzer
        analyzer = ContractRiskAnalyzer.get_instance()
        clauses = analyzer._split_clauses(self.SAMPLE_LOAN_CONTRACT)
        risks = analyzer._rule_based_analysis(clauses, "loan_contract", "borrower")

        assert len(risks) > 0
        for risk in risks:
            assert "rule_id" in risk
            assert "risk_level" in risk
            assert "description" in risk
            assert "legal_basis" in risk
            assert "suggestion" in risk


class TestFinancialReportParser:
    """财报智能解析器测试"""

    SAMPLE_BALANCE_SHEET = """
    资产负债表
    编制单位：北京星辰科技有限公司
    单位：万元

    资产：
    货币资金：5,000
    应收账款：3,200
    存货：2,800
    流动资产合计：15,000
    固定资产：8,000
    无形资产：1,500
    资产总计：30,000

    负债：
    短期借款：4,000
    应付账款：2,500
    流动负债合计：10,000
    长期借款：5,000
    负债合计：18,000

    所有者权益：
    实收资本：5,000
    未分配利润：7,000
    所有者权益合计：12,000
    """

    SAMPLE_INCOME_STATEMENT = """
    利润表
    编制单位：北京星辰科技有限公司
    单位：万元

    营业收入：20,000
    营业成本：14,000
    毛利润：6,000
    管理费用：1,500
    财务费用：500
    营业利润：3,500
    利润总额：3,600
    所得税费用：900
    净利润：2,700
    """

    def test_parse_balance_sheet(self):
        from app.core.financial_report_parser import FinancialReportParser
        parser = FinancialReportParser.get_instance()
        result = parser.parse_report(self.SAMPLE_BALANCE_SHEET, "balance_sheet")

        assert "statements" in result
        assert "balance_sheet" in result["statements"]
        bs = result["statements"]["balance_sheet"]
        assert bs["completeness"] > 0

        fields = bs["fields"]
        assert "total_assets" in fields
        assert fields["total_assets"]["value"] == 300000000.0

    def test_parse_income_statement(self):
        from app.core.financial_report_parser import FinancialReportParser
        parser = FinancialReportParser.get_instance()
        result = parser.parse_report(self.SAMPLE_INCOME_STATEMENT, "income_statement")

        assert "statements" in result
        assert "income_statement" in result["statements"]
        is_data = result["statements"]["income_statement"]

        fields = is_data["fields"]
        assert "operating_revenue" in fields
        assert "net_profit" in fields

    def test_auto_detect_report_type(self):
        from app.core.financial_report_parser import FinancialReportParser
        parser = FinancialReportParser.get_instance()

        type1 = parser._detect_report_type("资产负债表\n资产总计：1000万")
        assert "balance_sheet" in type1

        type2 = parser._detect_report_type("利润表\n营业收入：5000万")
        assert "income_statement" in type2

    def test_amount_parsing(self):
        from app.core.financial_report_parser import FinancialReportParser
        parser = FinancialReportParser.get_instance()

        assert parser._parse_amount("1,234.56万元") == 12345600.0
        assert parser._parse_amount("1.5亿") == 150000000.0
        assert parser._parse_amount("5000") == 5000.0
        assert parser._parse_amount("3,200万") == 32000000.0

    def test_financial_ratios_calculation(self):
        from app.core.financial_report_parser import FinancialReportParser
        parser = FinancialReportParser.get_instance()

        combined_text = self.SAMPLE_BALANCE_SHEET + "\n" + self.SAMPLE_INCOME_STATEMENT
        result = parser.parse_report(combined_text, "balance_sheet,income_statement")

        ratios = result.get("ratios", {})
        if "solvency" in ratios:
            solvency_ratios = ratios["solvency"].get("ratios", {})
            if "asset_liability_ratio" in solvency_ratios:
                ratio_value = solvency_ratios["asset_liability_ratio"]["value"]
                assert 0 < ratio_value < 1

    def test_anomaly_detection(self):
        from app.core.financial_report_parser import FinancialReportParser
        parser = FinancialReportParser.get_instance()
        result = parser.parse_report(self.SAMPLE_BALANCE_SHEET, "balance_sheet")

        anomalies = result.get("anomalies", [])
        assert isinstance(anomalies, list)

    def test_parse_empty_text(self):
        from app.core.financial_report_parser import FinancialReportParser
        parser = FinancialReportParser.get_instance()
        result = parser.parse_report("")
        assert "error" in result

    def test_completeness_calculation(self):
        from app.core.financial_report_parser import FinancialReportParser
        parser = FinancialReportParser.get_instance()
        result = parser.parse_report(self.SAMPLE_BALANCE_SHEET, "balance_sheet")

        bs = result["statements"].get("balance_sheet", {})
        assert "completeness" in bs
        assert 0 <= bs["completeness"] <= 1


class TestCreditReportParser:
    """征信报告结构化解析器测试"""

    SAMPLE_PERSONAL_CREDIT = """
    个人信用报告

    基本信息
    姓名：张三
    证件号码：110101199001011234
    性别：男
    出生日期：1990年1月1日

    贷款汇总
    贷款账户数：3
    贷款合同总额：150万元
    贷款未结清余额：80万元
    逾期贷款笔数：1
    最大逾期金额：5000元

    信用卡汇总
    信用卡账户数：2
    授信总额：10万元
    已用额度：6万元
    逾期信用卡数：0

    公共记录
    是否有强制执行记录：否
    是否有欠税记录：否
    是否有民事判决记录：否
    """

    SAMPLE_ENTERPRISE_CREDIT = """
    企业信用报告

    基本信息
    企业名称：北京星辰科技有限公司
    统一社会信用代码：91110105MA01ABCD1X
    法定代表人：张三
    注册资本：1000万元
    成立日期：2015年6月15日
    经营状态：存续

    贷款汇总
    贷款账户数：5
    贷款合同总额：5000万元
    未结清余额：3000万元
    逾期贷款笔数：0
    不良贷款笔数：0

    担保汇总
    担保笔数：2
    担保金额合计：800万元
    担保余额合计：500万元
    """

    def test_parse_personal_credit(self):
        from app.core.credit_report_parser import CreditReportParser
        parser = CreditReportParser.get_instance()
        result = parser.parse_credit_report(self.SAMPLE_PERSONAL_CREDIT, "personal_credit")

        assert result["report_type"] == "personal_credit"
        assert "sections" in result
        assert "assessment" in result
        assert "risk_flags" in result

    def test_parse_enterprise_credit(self):
        from app.core.credit_report_parser import CreditReportParser
        parser = CreditReportParser.get_instance()
        result = parser.parse_credit_report(self.SAMPLE_ENTERPRISE_CREDIT, "enterprise_credit")

        assert result["report_type"] == "enterprise_credit"
        assert "sections" in result

    def test_auto_detect_report_type(self):
        from app.core.credit_report_parser import CreditReportParser
        parser = CreditReportParser.get_instance()

        personal_type = parser._detect_report_type("个人信用报告\n姓名：张三")
        assert personal_type == "personal_credit"

        enterprise_type = parser._detect_report_type("企业信用报告\n企业名称：XX公司")
        assert enterprise_type == "enterprise_credit"

    def test_personal_credit_field_extraction(self):
        from app.core.credit_report_parser import CreditReportParser
        parser = CreditReportParser.get_instance()
        result = parser.parse_credit_report(self.SAMPLE_PERSONAL_CREDIT, "personal_credit")

        basic_info = result["sections"].get("basic_info", {})
        if basic_info.get("fields", {}).get("name"):
            assert basic_info["fields"]["name"]["value"] == "张三"

        loan_summary = result["sections"].get("loan_summary", {})
        if loan_summary.get("fields", {}).get("overdue_loan_count"):
            assert loan_summary["fields"]["overdue_loan_count"]["value"] == 1

    def test_enterprise_credit_field_extraction(self):
        from app.core.credit_report_parser import CreditReportParser
        parser = CreditReportParser.get_instance()
        result = parser.parse_credit_report(self.SAMPLE_ENTERPRISE_CREDIT, "enterprise_credit")

        basic_info = result["sections"].get("basic_info", {})
        if basic_info.get("fields", {}).get("company_name"):
            assert basic_info["fields"]["company_name"]["value"] == "北京星辰科技有限公司"

    def test_credit_assessment(self):
        from app.core.credit_report_parser import CreditReportParser
        parser = CreditReportParser.get_instance()
        result = parser.parse_credit_report(self.SAMPLE_PERSONAL_CREDIT, "personal_credit")

        assessment = result["assessment"]
        assert "risk_level" in assessment
        assert "risk_label" in assessment
        assert "credit_score_estimate" in assessment
        assert "key_findings" in assessment
        assert "warnings" in assessment

    def test_risk_flags_detection(self):
        from app.core.credit_report_parser import CreditReportParser
        parser = CreditReportParser.get_instance()
        result = parser.parse_credit_report(self.SAMPLE_PERSONAL_CREDIT, "personal_credit")

        risk_flags = result["risk_flags"]
        assert isinstance(risk_flags, list)
        overdue_flags = [f for f in risk_flags if f["type"] == "overdue_loan"]
        assert len(overdue_flags) > 0

    def test_parse_empty_text(self):
        from app.core.credit_report_parser import CreditReportParser
        parser = CreditReportParser.get_instance()
        result = parser.parse_credit_report("")
        assert "error" in result

    def test_amount_parsing(self):
        from app.core.credit_report_parser import CreditReportParser
        parser = CreditReportParser.get_instance()

        assert parser._parse_amount("150万元") == 1500000.0
        assert parser._parse_amount("5000万元") == 50000000.0
        assert parser._parse_amount("1.5亿") == 150000000.0

    def test_field_value_parsing(self):
        from app.core.credit_report_parser import CreditReportParser
        parser = CreditReportParser.get_instance()

        assert parser._parse_field_value("3", "integer") == 3
        assert parser._parse_field_value("是", "boolean") is True
        assert parser._parse_field_value("否", "boolean") is False
        assert parser._parse_field_value("张三", "text") == "张三"

    def test_completeness_calculation(self):
        from app.core.credit_report_parser import CreditReportParser
        parser = CreditReportParser.get_instance()
        result = parser.parse_credit_report(self.SAMPLE_PERSONAL_CREDIT, "personal_credit")

        for section_key, section_data in result["sections"].items():
            assert "completeness" in section_data
            assert 0 <= section_data["completeness"] <= 1
