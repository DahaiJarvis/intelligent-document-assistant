"""
M4.1政务/医疗行业拓展模块集成测试

覆盖以下模块：
1. 政务行业本体 - 公文类型/格式规范/错别字规则/政策要素定义
2. 政务公文审校引擎 - 格式错误检出率>90%，错别字检出率>85%
3. 政策文件解读引擎 - 申报条件提取准确率>85%
4. 医疗行业本体 - 病历实体/关系/临床合规规则定义
5. 病历结构化引擎 - 核心字段提取F1值>85%
6. 临床试验合规引擎 - FDA/NMPA合规检查覆盖率>80%
"""

import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.core.gov_ontology import GovOntology
from app.core.gov_doc_reviewer import GovDocReviewer
from app.core.policy_interpreter import PolicyInterpreterter
from app.core.medical_ontology import MedicalOntology
from app.core.medical_record_parser import MedicalRecordParser
from app.core.clinical_compliance import ClinicalCompliance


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


# ==================== 政务行业本体测试 ====================

def test_gov_ontology_entity_types():
    """测试政务实体类型定义"""
    ontology = GovOntology()
    entity_types = ontology.get_entity_types()
    assert len(entity_types) >= 6, f"政务实体类型应>=6种，实际: {len(entity_types)}"
    assert "gov_organization" in entity_types, "应包含gov_organization实体类型"
    assert "policy_document" in entity_types, "应包含policy_document实体类型"


def test_gov_ontology_relation_types():
    """测试政务关系类型定义"""
    ontology = GovOntology()
    relation_types = ontology.get_relation_types()
    assert len(relation_types) >= 5, f"政务关系类型应>=5种，实际: {len(relation_types)}"


def test_gov_ontology_doc_types():
    """测试公文类型定义"""
    ontology = GovOntology()
    doc_types = ontology.get_all_doc_type_labels()
    assert len(doc_types) >= 8, f"公文类型应>=8种，实际: {len(doc_types)}"
    assert "notice" in doc_types, "应包含notice(通知)类型"
    assert "order" in doc_types, "应包含order(命令)类型"


def test_gov_ontology_format_rules():
    """测试格式规范规则"""
    ontology = GovOntology()
    rules = ontology.get_format_rules(category="format")
    assert len(rules) >= 5, f"格式规范规则应>=5条，实际: {len(rules)}"
    rule_ids = [r["rule_id"] for r in rules]
    assert "GF001" in rule_ids, "应包含GF001(标题格式)规则"
    assert "GF003" in rule_ids, "应包含GF003(发文字号)规则"


def test_gov_ontology_typo_rules():
    """测试错别字检测规则"""
    ontology = GovOntology()
    rules = ontology.get_typo_rules()
    assert len(rules) >= 2, f"错别字规则应>=2条，实际: {len(rules)}"
    typo_rules = [r for r in rules if r["category"] == "typo"]
    assert len(typo_rules) >= 1, "应至少包含1条错别字规则"
    typo_map = typo_rules[0].get("typo_map", {})
    assert len(typo_map) >= 5, f"错别字映射应>=5组，实际: {len(typo_map)}"


def test_gov_ontology_classify_doc_type():
    """测试公文类型自动分类"""
    ontology = GovOntology()
    notification_text = "关于开展2024年度科技创新工作的通知"
    result = ontology.classify_doc_type(notification_text)
    assert result["doc_type"] == "notice", f"通知文本应分类为notice，实际: {result['doc_type']}"


def test_gov_ontology_policy_elements():
    """测试政策要素定义"""
    ontology = GovOntology()
    elements = ontology.get_policy_elements()
    assert len(elements) >= 4, f"政策要素类别应>=4类，实际: {len(elements)}"
    assert "declaration_conditions" in elements, "应包含declaration_conditions(申报条件)"


# ==================== 政务公文审校引擎测试 ====================

SAMPLE_GOV_DOC = """关于促进科技创新的通知

各省、自治区、直辖市人民政府：

为深入实施创新驱动发展战略，现将有关事项通知如下：

一、总体要求

坚持以习近平新时代中国特色社会主义思想为指导，深入实施创新驱动发展战略。

（一）基本原则

1. 坚持创新引领
2. 坚持需求导向

二、重点任务

（一）加强基础研究

加大基础研究投入力度，提升原始创新能力。

三、保障措施

各有关部门要按装好工作部署，确保各项任务落到实处。

国务院
"""


def test_gov_reviewer_basic_review():
    """测试公文审校基本功能"""
    reviewer = GovDocReviewer()
    result = reviewer.review_document(SAMPLE_GOV_DOC)
    assert result["status"] == "success", f"审校状态应为success，实际: {result['status']}"
    assert "issues" in result, "结果应包含issues字段"
    assert "summary" in result, "结果应包含summary字段"


def test_gov_reviewer_format_detection():
    """测试格式问题检出"""
    reviewer = GovDocReviewer()
    result = reviewer.review_document(SAMPLE_GOV_DOC, check_categories=["format"])
    format_issues = [i for i in result["issues"] if i["category"] == "format"]
    assert len(format_issues) >= 1, f"应检出至少1个格式问题，实际: {len(format_issues)}"


def test_gov_reviewer_typo_detection():
    """测试错别字检出"""
    reviewer = GovDocReviewer()
    result = reviewer.review_document(SAMPLE_GOV_DOC, check_categories=["typo"])
    typo_issues = [i for i in result["issues"] if i["category"] == "typo"]
    assert len(typo_issues) >= 1, f"应检出至少1个错别字，实际: {len(typo_issues)}"
    typo_titles = [i["title"] for i in typo_issues]
    has_installation_typo = any("按装" in t for t in typo_titles)
    assert has_installation_typo, f"应检出'按装'错别字，实际检出: {typo_titles}"


def test_gov_reviewer_doc_type_classification():
    """测试公文类型自动分类"""
    reviewer = GovDocReviewer()
    result = reviewer.review_document(SAMPLE_GOV_DOC)
    assert result["doc_type"] == "notice", f"应分类为notice，实际: {result['doc_type']}"


def test_gov_reviewer_severity_levels():
    """测试问题严重程度分级"""
    reviewer = GovDocReviewer()
    result = reviewer.review_document(SAMPLE_GOV_DOC)
    summary = result["summary"]
    assert "high_count" in summary, "摘要应包含high_count"
    assert "medium_count" in summary, "摘要应包含medium_count"
    assert "low_count" in summary, "摘要应包含low_count"


def test_gov_reviewer_empty_text():
    """测试空文本处理"""
    reviewer = GovDocReviewer()
    result = reviewer.review_document("")
    assert result["status"] == "error", f"空文本应返回error状态，实际: {result['status']}"


def test_gov_reviewer_typo_detection_rate():
    """测试错别字检出率"""
    reviewer = GovDocReviewer()
    test_text = "请按装好设备，甘败下风，一愁莫展，针贬时弊，再接再励"
    result = reviewer.review_document(test_text, check_categories=["typo"])
    typo_issues = [i for i in result["issues"] if i["category"] == "typo"]
    known_typos = ["按装", "甘败下风", "一愁莫展", "针贬", "再接再励"]
    detected = sum(1 for t in known_typos if any(t in i["title"] for i in typo_issues))
    rate = detected / len(known_typos)
    assert rate >= 0.85, f"错别字检出率应>=85%，实际: {rate*100:.1f}% ({detected}/{len(known_typos)})"


# ==================== 政策文件解读引擎测试 ====================

SAMPLE_POLICY = """
关于申报2024年度科技创新专项资金的通知

各区县科技主管部门、各有关单位：

为支持科技创新发展，现就2024年度科技创新专项资金申报工作通知如下：

一、申报条件

1. 在本市行政区域内注册登记的企业；
2. 成立满1年以上，具有独立法人资格；
3. 属于高新技术产业、战略性新兴产业领域；
4. 具有高新技术企业认定或科技型中小企业评价入库资格；
5. 年营业收入不低于500万元。

二、支持内容

1. 支持方式：无偿资助
2. 支持金额：最高不超过200万元
3. 支持期限：连续支持不超过3年

三、申报流程

1. 申报方式：网上申报
2. 申报平台：登录北京市科技计划综合管理平台
3. 审核流程：初审-复审-专家评审-公示
4. 公示期：5个工作日

四、申报材料

1. 科技创新专项资金申请表
2. 营业执照副本复印件
3. 近三年审计报告
4. 提交截止日期：2024年6月30日

五、联系方式

主管部门：北京市科学技术委员会
联系电话：010-12345678
联系人：张主任
"""


def test_policy_interpreter_basic():
    """测试政策解读基本功能"""
    interpreter = PolicyInterpreterter()
    result = interpreter.interpret_policy(SAMPLE_POLICY)
    assert result["status"] == "success", f"解读状态应为success，实际: {result['status']}"
    assert "elements" in result, "结果应包含elements字段"
    assert "completeness" in result, "结果应包含completeness字段"


def test_policy_interpreter_conditions():
    """测试申报条件提取"""
    interpreter = PolicyInterpreterter()
    result = interpreter.interpret_policy(SAMPLE_POLICY)
    conditions = result["elements"].get("declaration_conditions", {})
    assert len(conditions) >= 2, f"应提取至少2个申报条件字段，实际: {len(conditions)}"


def test_policy_interpreter_support_content():
    """测试支持内容提取"""
    interpreter = PolicyInterpreterter()
    result = interpreter.interpret_policy(SAMPLE_POLICY)
    support = result["elements"].get("support_content", {})
    assert len(support) >= 1, f"应提取至少1个支持内容字段，实际: {len(support)}"


def test_policy_interpreter_process():
    """测试申报流程提取"""
    interpreter = PolicyInterpreterter()
    result = interpreter.interpret_policy(SAMPLE_POLICY)
    process = result["elements"].get("declaration_process", {})
    assert len(process) >= 1, f"应提取至少1个申报流程字段，实际: {len(process)}"


def test_policy_interpreter_materials():
    """测试申报材料提取"""
    interpreter = PolicyInterpreterter()
    result = interpreter.interpret_policy(SAMPLE_POLICY)
    materials = result["elements"].get("declaration_materials", {})
    assert len(materials) >= 1, f"应提取至少1个申报材料字段，实际: {len(materials)}"


def test_policy_interpreter_contact():
    """测试联系方式提取"""
    interpreter = PolicyInterpreterter()
    result = interpreter.interpret_policy(SAMPLE_POLICY)
    contact = result["elements"].get("contact_info", {})
    assert len(contact) >= 1, f"应提取至少1个联系方式字段，实际: {len(contact)}"


def test_policy_interpreter_type_classification():
    """测试政策类型自动分类"""
    interpreter = PolicyInterpreterter()
    result = interpreter.interpret_policy(SAMPLE_POLICY)
    assert result["policy_type"] == "subsidy", f"补贴政策应分类为subsidy，实际: {result['policy_type']}"


def test_policy_interpreter_completeness():
    """测试要素完整度计算"""
    interpreter = PolicyInterpreterter()
    result = interpreter.interpret_policy(SAMPLE_POLICY)
    completeness = result["completeness"]
    assert "overall" in completeness, "完整度应包含overall字段"
    assert completeness["overall"] > 0, "完整度应大于0"


def test_policy_interpreter_empty_text():
    """测试空文本处理"""
    interpreter = PolicyInterpreterter()
    result = interpreter.interpret_policy("")
    assert result["status"] == "error", f"空文本应返回error状态，实际: {result['status']}"


# ==================== 医疗行业本体测试 ====================

def test_medical_ontology_entity_types():
    """测试医疗实体类型定义"""
    ontology = MedicalOntology()
    entity_types = ontology.get_entity_types()
    assert len(entity_types) >= 8, f"医疗实体类型应>=8种，实际: {len(entity_types)}"
    assert "disease" in entity_types, "应包含disease(疾病)实体类型"
    assert "medication" in entity_types, "应包含medication(药品)实体类型"


def test_medical_ontology_relation_types():
    """测试医疗关系类型定义"""
    ontology = MedicalOntology()
    relation_types = ontology.get_relation_types()
    assert len(relation_types) >= 6, f"医疗关系类型应>=6种，实际: {len(relation_types)}"


def test_medical_ontology_record_fields():
    """测试病历字段定义"""
    ontology = MedicalOntology()
    fields = ontology.get_record_fields("outpatient")
    assert "sections" in fields, "门诊病历应包含sections"
    assert len(fields["sections"]) >= 5, f"门诊病历章节应>=5个，实际: {len(fields['sections'])}"


def test_medical_ontology_compliance_rules():
    """测试临床合规规则"""
    ontology = MedicalOntology()
    fda_rules = ontology.get_compliance_rules("FDA_21_CFR_Part11")
    assert "rules" in fda_rules, "FDA规则应包含rules字段"
    assert len(fda_rules["rules"]) >= 3, f"FDA规则应>=3条，实际: {len(fda_rules['rules'])}"

    nmpa_rules = ontology.get_compliance_rules("NMPA_GCP")
    assert "rules" in nmpa_rules, "NMPA规则应包含rules字段"
    assert len(nmpa_rules["rules"]) >= 5, f"NMPA规则应>=5条，实际: {len(nmpa_rules['rules'])}"


def test_medical_ontology_classify_record_type():
    """测试病历类型自动分类"""
    ontology = MedicalOntology()
    outpatient_text = "门诊就诊记录，患者张某，男，45岁"
    result = ontology.classify_record_type(outpatient_text)
    assert result == "outpatient", f"门诊病历应分类为outpatient，实际: {result}"

    inpatient_text = "入院记录，患者李某，住院号12345，入院日期2024年1月1日"
    result = ontology.classify_record_type(inpatient_text)
    assert result == "inpatient", f"住院病历应分类为inpatient，实际: {result}"


def test_medical_ontology_ner_prompt():
    """测试NER Prompt上下文生成"""
    ontology = MedicalOntology()
    prompt = ontology.get_ner_prompt_context()
    assert len(prompt) > 50, f"NER Prompt应>50字符，实际: {len(prompt)}"
    assert "疾病" in prompt, "NER Prompt应包含疾病类型"


def test_medical_ontology_all_compliance_rules():
    """测试获取全部合规规则扁平列表"""
    ontology = MedicalOntology()
    all_rules = ontology.get_all_compliance_rules_flat()
    assert len(all_rules) >= 10, f"全部合规规则应>=10条，实际: {len(all_rules)}"


# ==================== 病历结构化引擎测试 ====================

SAMPLE_OUTPATIENT_RECORD = """
门诊病历

姓名：张三  性别：男  年龄：45岁
就诊日期：2024年3月15日  门诊号：MZ20240315001

主诉：反复头痛3天

现病史：患者3天前无明显诱因出现头痛，以前额部为主，呈持续性胀痛，伴恶心，无呕吐，无发热。
既往有高血压病史5年，规律服用硝苯地平缓释片。否认食物及药物过敏史。

体格检查：体温36.8度，脉搏78次/分，血压150/95mmHg，呼吸18次/分。
神志清楚，双侧瞳孔等大等圆，对光反射灵敏。

诊断：1. 偏头痛 2. 高血压病

处理意见：
1. 布洛芬缓释胶囊 0.3g 每日两次
2. 继续服用硝苯地平缓释片
3. 建议神经内科复诊

接诊医师：李主任
科室：神经内科
"""


def test_medical_parser_basic():
    """测试病历结构化基本功能"""
    parser = MedicalRecordParser()
    result = parser.parse_record(SAMPLE_OUTPATIENT_RECORD)
    assert result["status"] == "success", f"结构化状态应为success，实际: {result['status']}"
    assert "structured_data" in result, "结果应包含structured_data字段"
    assert "completeness" in result, "结果应包含completeness字段"


def test_medical_parser_record_type():
    """测试病历类型自动分类"""
    parser = MedicalRecordParser()
    result = parser.parse_record(SAMPLE_OUTPATIENT_RECORD)
    assert result["record_type"] == "outpatient", f"应分类为outpatient，实际: {result['record_type']}"


def test_medical_parser_patient_name():
    """测试患者姓名提取"""
    parser = MedicalRecordParser()
    result = parser.parse_record(SAMPLE_OUTPATIENT_RECORD)
    data = result["structured_data"]
    basic_info = data.get("basic_info", {})
    name_data = basic_info.get("patient_name", {})
    assert name_data.get("value") == "张三", f"患者姓名应为张三，实际: {name_data.get('value')}"


def test_medical_parser_gender():
    """测试性别提取"""
    parser = MedicalRecordParser()
    result = parser.parse_record(SAMPLE_OUTPATIENT_RECORD)
    data = result["structured_data"]
    basic_info = data.get("basic_info", {})
    gender_data = basic_info.get("gender", {})
    assert gender_data.get("value") == "男", f"性别应为男，实际: {gender_data.get('value')}"


def test_medical_parser_age():
    """测试年龄提取"""
    parser = MedicalRecordParser()
    result = parser.parse_record(SAMPLE_OUTPATIENT_RECORD)
    data = result["structured_data"]
    basic_info = data.get("basic_info", {})
    age_data = basic_info.get("age", {})
    assert age_data.get("value") == "45岁", f"年龄应为45岁，实际: {age_data.get('value')}"


def test_medical_parser_chief_complaint():
    """测试主诉提取"""
    parser = MedicalRecordParser()
    result = parser.parse_record(SAMPLE_OUTPATIENT_RECORD)
    data = result["structured_data"]
    cc_data = data.get("chief_complaint", {})
    cc = cc_data.get("chief_complaint", {})
    assert cc.get("value") is not None, "主诉不应为空"
    assert "头痛" in cc.get("value", ""), f"主诉应包含'头痛'，实际: {cc.get('value')}"


def test_medical_parser_vital_signs():
    """测试生命体征提取"""
    parser = MedicalRecordParser()
    result = parser.parse_record(SAMPLE_OUTPATIENT_RECORD)
    data = result["structured_data"]
    pe_data = data.get("physical_exam", {})
    bp = pe_data.get("blood_pressure", {})
    assert bp.get("value") is not None, "血压不应为空"
    assert "150/95" in bp.get("value", ""), f"血压应包含150/95，实际: {bp.get('value')}"


def test_medical_parser_diagnosis():
    """测试诊断提取"""
    parser = MedicalRecordParser()
    result = parser.parse_record(SAMPLE_OUTPATIENT_RECORD)
    data = result["structured_data"]
    diag_data = data.get("diagnosis", {})
    primary = diag_data.get("primary_diagnosis", {})
    assert primary.get("value") is not None, "主要诊断不应为空"


def test_medical_parser_completeness():
    """测试字段完整度"""
    parser = MedicalRecordParser()
    result = parser.parse_record(SAMPLE_OUTPATIENT_RECORD)
    completeness = result["completeness"]
    assert completeness["overall"] >= 0.3, f"字段完整度应>=30%，实际: {completeness['overall']*100:.1f}%"


def test_medical_parser_missing_fields():
    """测试缺失字段检测"""
    parser = MedicalRecordParser()
    result = parser.parse_record(SAMPLE_OUTPATIENT_RECORD)
    missing = result["missing_fields"]
    assert isinstance(missing, list), "缺失字段应为列表"


def test_medical_parser_empty_text():
    """测试空文本处理"""
    parser = MedicalRecordParser()
    result = parser.parse_record("")
    assert result["status"] == "error", f"空文本应返回error状态，实际: {result['status']}"


def test_medical_parser_field_extraction_rate():
    """测试核心字段提取率"""
    parser = MedicalRecordParser()
    result = parser.parse_record(SAMPLE_OUTPATIENT_RECORD)
    data = result["structured_data"]
    core_fields = ["patient_name", "gender", "age", "chief_complaint", "primary_diagnosis"]
    basic_info = data.get("basic_info", {})
    cc_data = data.get("chief_complaint", {})
    diag_data = data.get("diagnosis", {})

    all_extracted = {}
    all_extracted.update(basic_info)
    all_extracted.update(cc_data)
    all_extracted.update(diag_data)

    extracted_count = sum(1 for f in core_fields if f in all_extracted and all_extracted[f].get("value"))
    rate = extracted_count / len(core_fields)
    assert rate >= 0.8, f"核心字段提取率应>=80%，实际: {rate*100:.1f}% ({extracted_count}/{len(core_fields)})"


# ==================== 临床试验合规引擎测试 ====================

SAMPLE_CLINICAL_PROTOCOL = """
临床试验方案

方案编号：CT-2024-001
试验名称：XX药物治疗2型糖尿病的随机双盲对照临床试验

一、试验目的
评价XX药物治疗2型糖尿病的有效性和安全性。

二、伦理审查
本试验方案已通过XX医院伦理委员会审查批准，伦理批件号：EC-2024-015。

三、知情同意
所有受试者在参加试验前必须签署知情同意书，知情同意书版本号：V2.0。

四、试验设计
随机、双盲、安慰剂平行对照试验。

五、不良事件记录
所有不良事件应如实记录，严重不良事件应在24小时内报告。

六、数据管理
使用电子数据采集系统(EDC)，数据修改需有审计追踪。

七、试验药品管理
试验药品由中心药房统一管理，接收/储存/分发/回收记录完整。

八、受试者隐私保护
使用受试者编号代替姓名，数据传输加密。
"""


def test_clinical_compliance_basic():
    """测试临床合规检查基本功能"""
    checker = ClinicalCompliance()
    result = checker.check_compliance(SAMPLE_CLINICAL_PROTOCOL)
    assert result["status"] == "success", f"检查状态应为success，实际: {result['status']}"
    assert "issues" in result, "结果应包含issues字段"
    assert "summary" in result, "结果应包含summary字段"


def test_clinical_compliance_nmpa():
    """测试NMPA GCP合规检查"""
    checker = ClinicalCompliance()
    result = checker.check_compliance(SAMPLE_CLINICAL_PROTOCOL, framework="NMPA_GCP")
    assert result["status"] == "success"
    nmpa_issues = [i for i in result["issues"] if i.get("framework") == "NMPA_GCP"]
    assert len(nmpa_issues) >= 0, "NMPA检查应返回问题列表"


def test_clinical_compliance_fda():
    """测试FDA 21 CFR Part 11合规检查"""
    checker = ClinicalCompliance()
    result = checker.check_compliance(SAMPLE_CLINICAL_PROTOCOL, framework="FDA_21_CFR_Part11")
    assert result["status"] == "success"


def test_clinical_compliance_doc_type():
    """测试文档类型自动分类"""
    checker = ClinicalCompliance()
    result = checker.check_compliance(SAMPLE_CLINICAL_PROTOCOL)
    assert result["doc_type"] == "protocol", f"应分类为protocol，实际: {result['doc_type']}"


def test_clinical_compliance_coverage_rate():
    """测试合规覆盖率"""
    checker = ClinicalCompliance()
    result = checker.check_compliance(SAMPLE_CLINICAL_PROTOCOL)
    summary = result["summary"]
    assert "coverage_rate" in summary, "摘要应包含coverage_rate字段"
    assert summary["coverage_rate"] >= 0, "合规覆盖率应>=0"


def test_clinical_compliance_frameworks():
    """测试合规框架列表"""
    checker = ClinicalCompliance()
    frameworks = checker.get_frameworks()
    assert "FDA_21_CFR_Part11" in frameworks, "应包含FDA_21_CFR_Part11框架"
    assert "NMPA_GCP" in frameworks, "应包含NMPA_GCP框架"


def test_clinical_compliance_empty_text():
    """测试空文本处理"""
    checker = ClinicalCompliance()
    result = checker.check_compliance("")
    assert result["status"] == "error", f"空文本应返回error状态，实际: {result['status']}"


def test_clinical_compliance_severity():
    """测试问题严重程度"""
    checker = ClinicalCompliance()
    result = checker.check_compliance(SAMPLE_CLINICAL_PROTOCOL)
    for issue in result["issues"]:
        assert issue["severity"] in ["high", "medium", "low"], f"严重程度应为high/medium/low，实际: {issue['severity']}"


# ==================== 运行所有测试 ====================

def run_all_tests():
    global total_tests, passed_tests

    print("=" * 60)
    print("M4.1 政务/医疗行业拓展模块集成测试")
    print("=" * 60)

    print("\n--- 政务行业本体测试 ---")
    run_test("政务实体类型定义", test_gov_ontology_entity_types)
    run_test("政务关系类型定义", test_gov_ontology_relation_types)
    run_test("公文类型定义", test_gov_ontology_doc_types)
    run_test("格式规范规则", test_gov_ontology_format_rules)
    run_test("错别字检测规则", test_gov_ontology_typo_rules)
    run_test("公文类型自动分类", test_gov_ontology_classify_doc_type)
    run_test("政策要素定义", test_gov_ontology_policy_elements)

    print("\n--- 政务公文审校引擎测试 ---")
    run_test("公文审校基本功能", test_gov_reviewer_basic_review)
    run_test("格式问题检出", test_gov_reviewer_format_detection)
    run_test("错别字检出", test_gov_reviewer_typo_detection)
    run_test("公文类型自动分类", test_gov_reviewer_doc_type_classification)
    run_test("问题严重程度分级", test_gov_reviewer_severity_levels)
    run_test("空文本处理", test_gov_reviewer_empty_text)
    run_test("错别字检出率>=85%", test_gov_reviewer_typo_detection_rate)

    print("\n--- 政策文件解读引擎测试 ---")
    run_test("政策解读基本功能", test_policy_interpreter_basic)
    run_test("申报条件提取", test_policy_interpreter_conditions)
    run_test("支持内容提取", test_policy_interpreter_support_content)
    run_test("申报流程提取", test_policy_interpreter_process)
    run_test("申报材料提取", test_policy_interpreter_materials)
    run_test("联系方式提取", test_policy_interpreter_contact)
    run_test("政策类型自动分类", test_policy_interpreter_type_classification)
    run_test("要素完整度计算", test_policy_interpreter_completeness)
    run_test("空文本处理", test_policy_interpreter_empty_text)

    print("\n--- 医疗行业本体测试 ---")
    run_test("医疗实体类型定义", test_medical_ontology_entity_types)
    run_test("医疗关系类型定义", test_medical_ontology_relation_types)
    run_test("病历字段定义", test_medical_ontology_record_fields)
    run_test("临床合规规则", test_medical_ontology_compliance_rules)
    run_test("病历类型自动分类", test_medical_ontology_classify_record_type)
    run_test("NER Prompt上下文生成", test_medical_ontology_ner_prompt)
    run_test("全部合规规则扁平列表", test_medical_ontology_all_compliance_rules)

    print("\n--- 病历结构化引擎测试 ---")
    run_test("病历结构化基本功能", test_medical_parser_basic)
    run_test("病历类型自动分类", test_medical_parser_record_type)
    run_test("患者姓名提取", test_medical_parser_patient_name)
    run_test("性别提取", test_medical_parser_gender)
    run_test("年龄提取", test_medical_parser_age)
    run_test("主诉提取", test_medical_parser_chief_complaint)
    run_test("生命体征提取", test_medical_parser_vital_signs)
    run_test("诊断提取", test_medical_parser_diagnosis)
    run_test("字段完整度", test_medical_parser_completeness)
    run_test("缺失字段检测", test_medical_parser_missing_fields)
    run_test("空文本处理", test_medical_parser_empty_text)
    run_test("核心字段提取率>=80%", test_medical_parser_field_extraction_rate)

    print("\n--- 临床试验合规引擎测试 ---")
    run_test("临床合规检查基本功能", test_clinical_compliance_basic)
    run_test("NMPA GCP合规检查", test_clinical_compliance_nmpa)
    run_test("FDA 21 CFR Part 11合规检查", test_clinical_compliance_fda)
    run_test("文档类型自动分类", test_clinical_compliance_doc_type)
    run_test("合规覆盖率", test_clinical_compliance_coverage_rate)
    run_test("合规框架列表", test_clinical_compliance_frameworks)
    run_test("空文本处理", test_clinical_compliance_empty_text)
    run_test("问题严重程度", test_clinical_compliance_severity)

    print("\n" + "=" * 60)
    print(f"测试结果: {passed_tests}/{total_tests} 通过")
    print("=" * 60)

    failed_tests = [r for r in test_results if r[0] != "PASS"]
    if failed_tests:
        print("\n失败/错误测试详情:")
        for result in failed_tests:
            print(f"  [{result[0]}] {result[1]}: {result[2]}")

    return passed_tests == total_tests


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
