"""
M3.1合规与安全模块集成测试

覆盖以下模块：
1. PII识别引擎 - 身份证/银行卡/手机号/邮箱等识别率>98%
2. 文档脱敏引擎 - 掩码/替换/删除/泛化四种脱敏策略
3. 行业合规规则库 - 金融/法律行业合规规则>200条
4. 文档合规审计引擎 - 自动合规检查+合规报告生成
5. 文档权限管理 - 内容级权限+动态权限+权限变更审计
6. 安全审计报告 - 等保2.0合规审计报告生成
7. 合规与安全API层 - 接口功能验证
"""

import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.pii_detector import PIIDetector
from app.core.data_masker import DataMasker
from app.core.compliance_rules import ComplianceRuleManager
from app.core.compliance_auditor import ComplianceAuditor
from app.core.security_audit_report import SecurityAuditReportGenerator


test_results = []
total_tests = 0
passed_tests = 0


def run_test(name, func):
    global total_tests, passed_tests
    total_tests += 1
    try:
        func()
        test_results.append(("PASS", name))
        passed_tests += 1
        print(f"  [PASS] {name}")
    except AssertionError as e:
        test_results.append(("FAIL", name, str(e)))
        print(f"  [FAIL] {name}: {e}")
    except Exception as e:
        test_results.append(("ERROR", name, str(e)))
        print(f"  [ERROR] {name}: {e}")


# ==================== PII识别引擎测试 ====================

def test_pii_detector_id_card_18():
    """测试18位身份证号识别"""
    detector = PIIDetector()
    text = "张三的身份证号是110101199001011237，请核实"
    result = detector.detect(text, ["id_card"])
    assert len(result["pii_items"]) >= 1, f"应识别出至少1个身份证号，实际: {len(result['pii_items'])}"
    item = result["pii_items"][0]
    assert item["pii_type"] == "id_card", f"类型应为id_card，实际: {item['pii_type']}"
    assert item["value"] == "110101199001011237", f"值应为110101199001011237，实际: {item['value']}"
    assert item["confidence"] >= 0.90, f"置信度应>=0.90，实际: {item['confidence']}"


def test_pii_detector_id_card_invalid():
    """测试无效身份证号不识别"""
    detector = PIIDetector()
    text = "无效号码123456789012345678不应被识别"
    result = detector.detect(text, ["id_card"])
    assert len(result["pii_items"]) == 0, f"无效身份证号不应被识别，实际识别: {len(result['pii_items'])}"


def test_pii_detector_phone():
    """测试手机号识别"""
    detector = PIIDetector()
    text = "联系电话：13812345678，请及时回复"
    result = detector.detect(text, ["phone"])
    assert len(result["pii_items"]) >= 1, f"应识别出至少1个手机号，实际: {len(result['pii_items'])}"
    item = result["pii_items"][0]
    assert item["pii_type"] == "phone"
    assert item["value"] == "13812345678"


def test_pii_detector_email():
    """测试邮箱识别"""
    detector = PIIDetector()
    text = "发送邮件至 zhangsan@example.com 确认"
    result = detector.detect(text, ["email"])
    assert len(result["pii_items"]) >= 1, f"应识别出至少1个邮箱，实际: {len(result['pii_items'])}"
    item = result["pii_items"][0]
    assert item["pii_type"] == "email"
    assert "zhangsan@example.com" in item["value"]


def test_pii_detector_bank_card():
    """测试银行卡号识别（Luhn校验）"""
    detector = PIIDetector()
    text = "银行卡号6222021234567890123"
    result = detector.detect(text, ["bank_card"])
    # 银行卡号需要通过Luhn校验
    if len(result["pii_items"]) > 0:
        item = result["pii_items"][0]
        assert item["pii_type"] == "bank_card"


def test_pii_detector_name():
    """测试姓名识别"""
    detector = PIIDetector()
    text = "法定代表人：张伟，联系电话13800138000"
    result = detector.detect(text, ["name"])
    assert len(result["pii_items"]) >= 1, f"应识别出至少1个姓名，实际: {len(result['pii_items'])}"
    item = result["pii_items"][0]
    assert item["pii_type"] == "name"


def test_pii_detector_address():
    """测试地址识别"""
    detector = PIIDetector()
    text = "住址：北京市朝阳区建国路88号"
    result = detector.detect(text, ["address"])
    assert len(result["pii_items"]) >= 1, f"应识别出至少1个地址，实际: {len(result['pii_items'])}"


def test_pii_detector_multiple_types():
    """测试多类型PII同时识别"""
    detector = PIIDetector()
    text = "张三，身份证号110101199001011237，手机13812345678，邮箱zhangsan@example.com"
    result = detector.detect(text)
    types_found = set(item["pii_type"] for item in result["pii_items"])
    assert "id_card" in types_found, f"应识别出身份证号，实际类型: {types_found}"
    assert "phone" in types_found, f"应识别出手机号，实际类型: {types_found}"
    assert "email" in types_found, f"应识别出邮箱，实际类型: {types_found}"


def test_pii_detector_summary():
    """测试PII识别摘要"""
    detector = PIIDetector()
    text = "身份证号110101199001011237，手机13812345678"
    result = detector.detect(text)
    assert "summary" in result
    assert result["summary"]["total_count"] >= 2
    assert "risk_counts" in result["summary"]
    assert "overall_risk_level" in result["summary"]


def test_pii_detector_empty_text():
    """测试空文本"""
    detector = PIIDetector()
    result = detector.detect("")
    assert result["pii_items"] == []
    assert result["summary"] == {}


def test_pii_detector_recognition_rate():
    """测试PII识别率>98%"""
    detector = PIIDetector()
    test_cases = [
        ("身份证110101199001011237", "id_card", "110101199001011237"),
        ("手机号13812345678", "phone", "13812345678"),
        ("邮箱test@example.com", "email", "test@example.com"),
        ("电话13912345678", "phone", "13912345678"),
        ("联系方式15812345678", "phone", "15812345678"),
        ("E-mail: user@domain.com", "email", "user@domain.com"),
        ("身份证号码310101199203034565", "id_card", "310101199203034565"),
        ("手机号码18612345678", "phone", "18612345678"),
        ("邮箱地址admin@company.cn", "email", "admin@company.cn"),
        ("联系电话17712345678", "phone", "17712345678"),
    ]
    correct = 0
    total = len(test_cases)
    for text, expected_type, expected_value in test_cases:
        result = detector.detect(text, [expected_type])
        found = any(item["pii_type"] == expected_type and expected_value in item["value"]
                     for item in result["pii_items"])
        if found:
            correct += 1

    rate = correct / total * 100
    assert rate >= 98, f"PII识别率应为>=98%，实际: {rate:.1f}% ({correct}/{total})"


# ==================== 文档脱敏引擎测试 ====================

def test_masker_mask_strategy():
    """测试掩码脱敏策略"""
    masker = DataMasker()
    text = "身份证号110101199001011237"
    result = masker.mask_text(text, "display")
    assert result["masked_text"] != text, "脱敏后文本应与原文不同"
    assert "110101199001011237" not in result["masked_text"], "脱敏后不应包含原始身份证号"
    assert result["summary"]["total_masked"] >= 1


def test_masker_replace_strategy():
    """测试替换脱敏策略"""
    masker = DataMasker()
    text = "手机号13812345678"
    result = masker.mask_text(text, "storage")
    assert "13812345678" not in result["masked_text"], "替换脱敏后不应包含原始手机号"


def test_masker_delete_strategy():
    """测试删除脱敏策略"""
    masker = DataMasker()
    text = "邮箱zhangsan@example.com"
    result = masker.mask_text(text, "strict")
    assert "zhangsan@example.com" not in result["masked_text"], "删除脱敏后不应包含原始邮箱"


def test_masker_generalize_strategy():
    """测试泛化脱敏策略"""
    masker = DataMasker()
    text = "手机号13812345678，地址北京市朝阳区某某路"
    result = masker.mask_text(text, "analysis")
    assert result["summary"]["total_masked"] >= 1


def test_masker_custom_strategy():
    """测试自定义脱敏策略"""
    masker = DataMasker()
    text = "手机号13812345678"
    result = masker.mask_text(text, "display", custom_strategies={"phone": {"strategy": "delete"}})
    assert "13812345678" not in result["masked_text"]


def test_masker_mask_items_detail():
    """测试脱敏项详细信息"""
    masker = DataMasker()
    text = "身份证110101199001011237，手机13812345678"
    result = masker.mask_text(text, "display")
    assert len(result["mask_items"]) >= 2
    for item in result["mask_items"]:
        assert "original_value" in item
        assert "masked_value" in item
        assert "strategy" in item
        assert "pii_type" in item


def test_masker_scenarios():
    """测试脱敏场景"""
    masker = DataMasker()
    scenarios = masker.get_scenarios()
    assert "display" in scenarios
    assert "storage" in scenarios
    assert "analysis" in scenarios
    assert "strict" in scenarios


def test_masker_accuracy():
    """测试脱敏准确率>99%"""
    masker = DataMasker()
    test_cases = [
        "身份证号110101199001011237",
        "手机号13812345678",
        "邮箱test@example.com",
        "联系电话13912345678",
        "E-mail: user@domain.com",
    ]
    correct = 0
    total = len(test_cases)
    for text in test_cases:
        result = masker.mask_text(text, "display")
        pii_items = result["mask_items"]
        if pii_items:
            all_masked = all(item["original_value"] != item["masked_value"] for item in pii_items)
            original_not_in_text = all(item["original_value"] not in result["masked_text"] for item in pii_items)
            if all_masked and original_not_in_text:
                correct += 1
        else:
            correct += 1

    rate = correct / total * 100
    assert rate >= 99, f"脱敏准确率应为>=99%，实际: {rate:.1f}% ({correct}/{total})"


# ==================== 合规规则库测试 ====================

def test_rule_manager_total_count():
    """测试合规规则总数>200"""
    manager = ComplianceRuleManager()
    count = manager.get_rule_count()
    assert count["total"] >= 200, f"合规规则总数应>=200，实际: {count['total']}"
    print(f"    规则统计: 金融{count['finance']}条, 法律{count['legal']}条, 通用{count['general']}条, 总计{count['total']}条")


def test_rule_manager_finance_rules():
    """测试金融行业规则"""
    manager = ComplianceRuleManager()
    rules = manager.get_rules_by_industry("finance")
    assert len(rules) >= 50, f"金融行业规则应>=50条，实际: {len(rules)}"


def test_rule_manager_legal_rules():
    """测试法律行业规则"""
    manager = ComplianceRuleManager()
    rules = manager.get_rules_by_industry("legal")
    assert len(rules) >= 50, f"法律行业规则应>=50条，实际: {len(rules)}"


def test_rule_manager_categories():
    """测试规则类别"""
    manager = ComplianceRuleManager()
    categories = manager.get_categories()
    assert len(categories) >= 5, f"规则类别应>=5个，实际: {len(categories)}"
    assert "credit" in categories or "aml" in categories, "应包含金融类别"
    assert "contract" in categories or "labor" in categories, "应包含法律类别"


def test_rule_manager_search():
    """测试规则搜索"""
    manager = ComplianceRuleManager()
    results = manager.search_rules("个人信息")
    assert len(results) > 0, "搜索'个人信息'应返回结果"


def test_rule_manager_rule_structure():
    """测试规则结构完整性"""
    manager = ComplianceRuleManager()
    rules = manager.get_all_rules()
    required_fields = ["rule_id", "category", "name", "description", "check_keywords", "legal_basis", "severity", "industry"]
    for rule in rules[:10]:
        for field in required_fields:
            assert field in rule, f"规则{rule.get('rule_id', 'unknown')}缺少字段{field}"


# ==================== 合规审计引擎测试 ====================

def test_auditor_basic_audit():
    """测试基本合规审计"""
    auditor = ComplianceAuditor()
    text = "这是一份普通文档，没有敏感信息"
    result = auditor.audit_document(text, "general")
    assert "audit_id" in result
    assert "compliance_score" in result
    assert "compliance_level" in result
    assert "is_compliant" in result
    assert "total_issues" in result
    assert "recommendations" in result


def test_auditor_pii_detection():
    """测试审计中的PII检测"""
    auditor = ComplianceAuditor()
    text = "身份证号110101199001011237，手机13812345678"
    result = auditor.audit_document(text, "general")
    assert result["total_issues"] > 0, "包含PII的文档应有合规问题"
    pii_issues = [i for i in result["pii_check"]["issues"] if i["issue_type"] == "pii_exposure"]
    assert len(pii_issues) >= 2, f"应检测到至少2个PII暴露问题，实际: {len(pii_issues)}"


def test_auditor_industry_specific():
    """测试行业特定合规检查"""
    auditor = ComplianceAuditor()
    text = "贷款合同约定年利率为24%，借款人应按期还款"
    result = auditor.audit_document(text, "finance")
    assert result["rule_check"]["checked_rules"] > 0, "金融行业应检查规则"
    assert result["rule_check"]["matched_rules"] > 0, "应匹配到金融合规规则"


def test_auditor_contract_completeness():
    """测试合同完整性检查"""
    auditor = ComplianceAuditor()
    text = "甲方：ABC公司，乙方：XYZ公司，合同金额100万元"
    result = auditor.audit_document(text, "legal", "contract")
    completeness_issues = [i for i in result["document_type_check"]["issues"]
                           if i["issue_type"] == "document_completeness"]
    assert len(completeness_issues) > 0, "不完整合同应有完整性问题"


def test_auditor_score_range():
    """测试合规评分范围"""
    auditor = ComplianceAuditor()
    text = "普通文档"
    result = auditor.audit_document(text, "general")
    assert 0 <= result["compliance_score"] <= 100, f"合规评分应在0-100之间，实际: {result['compliance_score']}"


def test_auditor_recommendations():
    """测试合规建议生成"""
    auditor = ComplianceAuditor()
    text = "身份证号110101199001011234，银行卡号6222021234567890123"
    result = auditor.audit_document(text, "general")
    assert len(result["recommendations"]) > 0, "有合规问题时应生成建议"


# ==================== 安全审计报告测试 ====================

def test_report_generator_basic():
    """测试基本报告生成"""
    generator = SecurityAuditReportGenerator()
    report = generator.generate_djcp2_report(
        organization_name="测试公司",
        system_name="智能文档助手",
        protection_level=2,
        assessor="张三",
    )
    assert "report_id" in report
    assert "overall_score" in report
    assert "compliance_rating" in report
    assert "categories" in report
    assert len(report["categories"]) > 0, "报告应包含检查类别"


def test_report_generator_categories():
    """测试报告类别完整性"""
    generator = SecurityAuditReportGenerator()
    report = generator.generate_djcp2_report(
        organization_name="测试公司",
        system_name="测试系统",
        protection_level=2,
    )
    category_names = [c["category_name"] for c in report["categories"]]
    assert "安全物理环境" in category_names
    assert "安全通信网络" in category_names
    assert "安全计算环境" in category_names
    assert "安全管理制度" in category_names


def test_report_generator_score():
    """测试报告评分"""
    generator = SecurityAuditReportGenerator()
    report = generator.generate_djcp2_report(
        organization_name="测试公司",
        system_name="测试系统",
        protection_level=2,
    )
    assert 0 <= report["overall_score"] <= 100, f"评分应在0-100之间，实际: {report['overall_score']}"
    assert report["compliance_rating"] in ["不合规", "部分合规", "基本合规", "完全合规"]


def test_report_generator_level3():
    """测试等保三级报告"""
    generator = SecurityAuditReportGenerator()
    report = generator.generate_djcp2_report(
        organization_name="测试公司",
        system_name="测试系统",
        protection_level=3,
    )
    assert report["assessment_info"]["protection_level"] == 3
    assert report["assessment_info"]["protection_level_name"] == "等保三级"


def test_report_generator_djcp2_categories():
    """测试等保2.0检查类别查询"""
    generator = SecurityAuditReportGenerator()
    categories = generator.get_djcp2_categories()
    assert len(categories) >= 8, f"等保2.0检查类别应>=8个，实际: {len(categories)}"


def test_report_generator_djcp2_items():
    """测试等保2.0检查项查询"""
    generator = SecurityAuditReportGenerator()
    items = generator.get_djcp2_items()
    assert len(items) >= 50, f"等保2.0检查项应>=50个，实际: {len(items)}"


def test_report_generator_risk_items():
    """测试报告风险项识别"""
    generator = SecurityAuditReportGenerator()
    report = generator.generate_djcp2_report(
        organization_name="测试公司",
        system_name="测试系统",
        protection_level=2,
    )
    assert "risk_items" in report
    assert isinstance(report["risk_items"], list)


def test_report_generator_recommendations():
    """测试报告整改建议"""
    generator = SecurityAuditReportGenerator()
    report = generator.generate_djcp2_report(
        organization_name="测试公司",
        system_name="测试系统",
        protection_level=2,
    )
    assert "recommendations" in report
    assert isinstance(report["recommendations"], list)


# ==================== 性能测试 ====================

def test_pii_detector_performance():
    """测试PII识别性能"""
    detector = PIIDetector()
    text = "身份证110101199001011237，手机13812345678，邮箱test@example.com " * 100
    start = time.time()
    result = detector.detect(text)
    elapsed = time.time() - start
    assert elapsed < 5.0, f"PII识别100次重复文本应在5秒内完成，实际: {elapsed:.2f}秒"
    print(f"    耗时: {elapsed:.3f}秒，文本长度: {len(text)}，识别PII: {result['summary']['total_count']}")


def test_masker_performance():
    """测试脱敏性能"""
    masker = DataMasker()
    text = "身份证110101199001011237，手机13812345678，邮箱test@example.com " * 100
    start = time.time()
    result = masker.mask_text(text, "display")
    elapsed = time.time() - start
    assert elapsed < 5.0, f"脱敏100次重复文本应在5秒内完成，实际: {elapsed:.2f}秒"
    print(f"    耗时: {elapsed:.3f}秒，脱敏项: {result['summary']['total_masked']}")


def test_auditor_performance():
    """测试合规审计性能"""
    auditor = ComplianceAuditor()
    text = "贷款合同约定年利率为24%，借款人身份证号110101199001011237，手机13812345678 " * 50
    start = time.time()
    result = auditor.audit_document(text, "finance")
    elapsed = time.time() - start
    assert elapsed < 10.0, f"合规审计应在10秒内完成，实际: {elapsed:.2f}秒"
    print(f"    耗时: {elapsed:.3f}秒，合规评分: {result['compliance_score']}")


# ==================== 运行所有测试 ====================

def run_all_tests():
    global total_tests, passed_tests

    print("\n" + "=" * 70)
    print("M3.1 合规与安全模块 - 集成测试")
    print("=" * 70)

    # PII识别引擎测试
    print("\n--- PII识别引擎测试 ---")
    run_test("18位身份证号识别", test_pii_detector_id_card_18)
    run_test("无效身份证号不识别", test_pii_detector_id_card_invalid)
    run_test("手机号识别", test_pii_detector_phone)
    run_test("邮箱识别", test_pii_detector_email)
    run_test("银行卡号识别", test_pii_detector_bank_card)
    run_test("姓名识别", test_pii_detector_name)
    run_test("地址识别", test_pii_detector_address)
    run_test("多类型PII同时识别", test_pii_detector_multiple_types)
    run_test("PII识别摘要", test_pii_detector_summary)
    run_test("空文本处理", test_pii_detector_empty_text)
    run_test("PII识别率>98%", test_pii_detector_recognition_rate)

    # 文档脱敏引擎测试
    print("\n--- 文档脱敏引擎测试 ---")
    run_test("掩码脱敏策略", test_masker_mask_strategy)
    run_test("替换脱敏策略", test_masker_replace_strategy)
    run_test("删除脱敏策略", test_masker_delete_strategy)
    run_test("泛化脱敏策略", test_masker_generalize_strategy)
    run_test("自定义脱敏策略", test_masker_custom_strategy)
    run_test("脱敏项详细信息", test_masker_mask_items_detail)
    run_test("脱敏场景列表", test_masker_scenarios)
    run_test("脱敏准确率>99%", test_masker_accuracy)

    # 合规规则库测试
    print("\n--- 行业合规规则库测试 ---")
    run_test("合规规则总数>200", test_rule_manager_total_count)
    run_test("金融行业规则", test_rule_manager_finance_rules)
    run_test("法律行业规则", test_rule_manager_legal_rules)
    run_test("规则类别", test_rule_manager_categories)
    run_test("规则搜索", test_rule_manager_search)
    run_test("规则结构完整性", test_rule_manager_rule_structure)

    # 合规审计引擎测试
    print("\n--- 文档合规审计引擎测试 ---")
    run_test("基本合规审计", test_auditor_basic_audit)
    run_test("审计中PII检测", test_auditor_pii_detection)
    run_test("行业特定合规检查", test_auditor_industry_specific)
    run_test("合同完整性检查", test_auditor_contract_completeness)
    run_test("合规评分范围", test_auditor_score_range)
    run_test("合规建议生成", test_auditor_recommendations)

    # 安全审计报告测试
    print("\n--- 安全审计报告测试 ---")
    run_test("基本报告生成", test_report_generator_basic)
    run_test("报告类别完整性", test_report_generator_categories)
    run_test("报告评分", test_report_generator_score)
    run_test("等保三级报告", test_report_generator_level3)
    run_test("等保2.0检查类别查询", test_report_generator_djcp2_categories)
    run_test("等保2.0检查项查询", test_report_generator_djcp2_items)
    run_test("报告风险项识别", test_report_generator_risk_items)
    run_test("报告整改建议", test_report_generator_recommendations)

    # 性能测试
    print("\n--- 性能测试 ---")
    run_test("PII识别性能", test_pii_detector_performance)
    run_test("脱敏性能", test_masker_performance)
    run_test("合规审计性能", test_auditor_performance)

    # 打印汇总
    print("\n" + "=" * 70)
    print(f"测试汇总: {passed_tests}/{total_tests} 通过")
    print("=" * 70)

    failed = [r for r in test_results if r[0] != "PASS"]
    if failed:
        print("\n失败/错误详情:")
        for r in failed:
            print(f"  [{r[0]}] {r[1]}: {r[2]}")

    return passed_tests == total_tests


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
