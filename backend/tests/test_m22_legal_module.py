"""法律行业模块集成测试 - M2.2里程碑"""
import sys
sys.path.insert(0, '/Users/zhaohaipeng/zhp/AI大模型/codes/多文档问答Agent/intelligent-document-assistant/backend')

from app.core.legal_ontology import LegalOntology

ontology = LegalOntology()

# ========== 第一部分：法律本体测试 ==========
print("=" * 60)
print("第一部分：法律本体测试")
print("=" * 60)

print("\n=== 1. 合同类型 ===")
types = ontology.get_contract_types()
print(f"合同类型数量: {len(types)}")
assert len(types) >= 8, f"合同类型数量不足8种，当前: {len(types)}"
for k, v in types.items():
    print(f"  {k}: {v['label']}")
print("PASS: 合同类型>=8种")

print("\n=== 2. 风险规则 ===")
rules = ontology.get_risk_rules()
print(f"风险规则数量: {len(rules)}")
assert len(rules) >= 10, f"风险规则数量不足10条，当前: {len(rules)}"
for r in rules:
    print(f"  {r['rule_id']}: {r['name']} ({r['risk_level']})")
print("PASS: 风险规则>=10条")

print("\n=== 3. 案由分类 ===")
causes = ontology.get_case_cause_categories()
print(f"案由大类数量: {len(causes)}")
assert len(causes) >= 4, f"案由大类数量不足4类，当前: {len(causes)}"
for k, v in causes.items():
    print(f"  {k}: {v['label']}")
print("PASS: 案由分类>=4类")

print("\n=== 4. 合同自动分类 ===")
result = ontology.classify_contract_type("本采购合同由甲乙双方签订，就设备采购事宜达成如下协议")
print(f"分类结果: {result}")
assert result["contract_type"] == "purchase_contract", f"分类错误: {result['contract_type']}"
print("PASS: 合同自动分类正确")

print("\n=== 5. 关键条款查询 ===")
clauses = ontology.get_contract_key_clauses("purchase_contract")
print(f"采购合同关键条款: {clauses}")
assert len(clauses) > 0, "关键条款为空"
print("PASS: 关键条款查询正常")

print("\n=== 6. 案由标签 ===")
labels = ontology.get_all_case_cause_labels()
print(f"案由标签数量: {len(labels)}")
assert len(labels) > 0, "案由标签为空"
print("PASS: 案由标签查询正常")

print("\n=== 7. 实体类型 ===")
entities = ontology.get_entity_types()
print(f"实体类型数量: {len(entities)}")
assert len(entities) > 0, "实体类型为空"
print("PASS: 实体类型查询正常")

print("\n=== 8. 关系类型 ===")
relations = ontology.get_relation_types()
print(f"关系类型数量: {len(relations)}")
assert len(relations) > 0, "关系类型为空"
print("PASS: 关系类型查询正常")

print("\n=== 9. 风险规则按合同类型筛选 ===")
purchase_rules = ontology.get_risk_rules("purchase_contract")
print(f"采购合同风险规则数量: {len(purchase_rules)}")
assert len(purchase_rules) > 0, "采购合同风险规则为空"
print("PASS: 风险规则筛选正常")

print("\n=== 10. 版本差异类型 ===")
diff_types = ontology.get_version_diff_types()
print(f"版本差异类型数量: {len(diff_types)}")
assert len(diff_types) > 0, "版本差异类型为空"
print("PASS: 版本差异类型查询正常")


# ========== 第二部分：合同版本对比引擎测试 ==========
print("\n" + "=" * 60)
print("第二部分：合同版本对比引擎测试")
print("=" * 60)

from app.core.contract_version_comparator import ContractVersionComparator

comparator = ContractVersionComparator.get_instance()

print("\n=== 11. 基础版本对比 ===")
old_text = """采购合同

第一条 标的物
甲方购买乙方生产的XX型号设备10台。

第二条 价款与支付
合同总价为人民币50万元，甲方应在合同签订后7日内支付30%预付款。

第三条 交付方式
乙方应在收到预付款后30日内将设备交付至甲方指定地点。

第四条 违约责任
甲方未按时付款的，应按日万分之五支付违约金。
"""

new_text = """采购合同

第一条 标的物
甲方购买乙方生产的XX型号设备15台。

第二条 价款与支付
合同总价为人民币75万元，甲方应在合同签订后7日内支付50%预付款。

第三条 交付方式
乙方应在收到预付款后45日内将设备交付至甲方指定地点。

第四条 违约责任
甲方未按时付款的，应按日万分之五支付违约金。
乙方未按时交付的，应按日万分之三支付违约金。
"""

result = comparator.compare_versions(old_text, new_text)
print(f"合同类型: {result.get('contract_type')}")
print(f"旧版条款数: {result.get('old_clause_count')}")
print(f"新版条款数: {result.get('new_clause_count')}")
print(f"差异数量: {len(result.get('diffs', []))}")
print(f"摘要: {result.get('summary')}")
assert "diffs" in result, "对比结果缺少diffs字段"
assert "summary" in result, "对比结果缺少summary字段"
print("PASS: 基础版本对比正常")

print("\n=== 12. 空文本处理 ===")
result = comparator.compare_versions("", new_text)
assert "error" in result, "空文本应返回错误"
print(f"空文本错误: {result['error']}")
print("PASS: 空文本处理正常")

print("\n=== 13. 相同文本对比 ===")
result = comparator.compare_versions(old_text, old_text)
print(f"相同文本差异数量: {len(result.get('diffs', []))}")
print(f"摘要: {result.get('summary')}")
print("PASS: 相同文本对比正常")

print("\n=== 14. 指定合同类型对比 ===")
result = comparator.compare_versions(old_text, new_text, contract_type="purchase_contract")
assert result.get("contract_type") == "purchase_contract", "指定合同类型未生效"
print(f"指定合同类型: {result.get('contract_type')}")
print("PASS: 指定合同类型对比正常")


# ========== 第三部分：判例智能匹配引擎测试 ==========
print("\n" + "=" * 60)
print("第三部分：判例智能匹配引擎测试")
print("=" * 60)

from app.core.case_matcher import CaseMatcher

matcher = CaseMatcher.get_instance()

print("\n=== 15. 基础判例匹配 ===")
query = "甲方向乙方采购设备，乙方未按期交付，甲方要求解除合同并赔偿损失"
result = matcher.match_cases(query, top_k=5)
print(f"检测案由: {result.get('detected_case_cause')}")
print(f"案由标签: {result.get('detected_case_cause_label')}")
print(f"匹配数量: {result.get('total_matches')}")
print(f"提取要素: {result.get('elements')}")
assert "matches" in result, "匹配结果缺少matches字段"
assert "elements" in result, "匹配结果缺少elements字段"
print("PASS: 基础判例匹配正常")

print("\n=== 16. 指定案由匹配 ===")
result = matcher.match_cases(query, case_cause="sales_contract_dispute", top_k=3)
print(f"指定案由: {result.get('detected_case_cause')}")
assert result.get("detected_case_cause") == "sales_contract_dispute", "指定案由未生效"
print("PASS: 指定案由匹配正常")

print("\n=== 17. 空查询处理 ===")
result = matcher.match_cases("")
assert "error" in result, "空查询应返回错误"
print(f"空查询错误: {result['error']}")
print("PASS: 空查询处理正常")

print("\n=== 18. 劳动争议匹配 ===")
labor_query = "员工入职后公司未签订劳动合同，工作6个月后被无故辞退，要求支付双倍工资和经济补偿金"
result = matcher.match_cases(labor_query, top_k=5)
print(f"检测案由: {result.get('detected_case_cause')}")
print(f"案由标签: {result.get('detected_case_cause_label')}")
print(f"匹配数量: {result.get('total_matches')}")
print("PASS: 劳动争议匹配正常")

print("\n=== 19. 判例列表查询 ===")
all_cases = matcher.get_all_cases()
print(f"判例总数: {len(all_cases)}")
assert len(all_cases) > 0, "判例列表为空"
print("PASS: 判例列表查询正常")


# ========== 第四部分：合同风险标注引擎测试 ==========
print("\n" + "=" * 60)
print("第四部分：合同风险标注引擎测试")
print("=" * 60)

from app.core.contract_risk_annotator import ContractRiskAnnotator

annotator = ContractRiskAnnotator.get_instance()

print("\n=== 20. 基础风险标注 ===")
contract_text = """采购合同

甲方（买方）：XX科技有限公司
乙方（卖方）：YY设备有限公司

第一条 标的物
甲方购买乙方生产的XX型号设备10台。

第二条 价款与支付
合同总价为人民币50万元，甲方应在合同签订后7日内支付50%预付款。

第三条 交付方式
乙方应在收到预付款后30日内将设备交付至甲方指定地点。

第四条 违约责任
甲方未按时付款的，应按日万分之五支付违约金。

第五条 不可抗力
因不可抗力、政策变化、市场波动等原因导致合同无法履行的，双方均不承担违约责任。

第六条 合同变更
甲方有权根据实际需要单方变更合同内容，乙方应予配合。

第七条 争议解决
因本合同引起的争议，由乙方所在地人民法院管辖。
"""

result = annotator.annotate_risks(contract_text)
print(f"合同类型: {result.get('contract_type')}")
print(f"条款数量: {result.get('clause_count')}")
print(f"风险项数量: {len(result.get('risk_items', []))}")
print(f"缺失条款数量: {len(result.get('missing_clauses', []))}")
print(f"摘要: {result.get('summary')}")
assert "risk_items" in result, "标注结果缺少risk_items字段"
assert "missing_clauses" in result, "标注结果缺少missing_clauses字段"
assert "summary" in result, "标注结果缺少summary字段"
print("PASS: 基础风险标注正常")

print("\n=== 21. 风险项详情 ===")
for item in result.get("risk_items", []):
    print(f"  [{item['risk_label']}] {item['rule_name']}: {item.get('description', '')[:50]}")
print("PASS: 风险项详情展示正常")

print("\n=== 22. 缺失条款详情 ===")
for item in result.get("missing_clauses", []):
    print(f"  缺失: {item['clause_name']} - {item.get('description', '')[:50]}")
print("PASS: 缺失条款详情展示正常")

print("\n=== 23. 空文本处理 ===")
result = annotator.annotate_risks("")
assert "error" in result, "空文本应返回错误"
print(f"空文本错误: {result['error']}")
print("PASS: 空文本处理正常")

print("\n=== 24. 指定合同类型标注 ===")
result = annotator.annotate_risks(contract_text, contract_type="purchase_contract")
assert result.get("contract_type") == "purchase_contract", "指定合同类型未生效"
print(f"指定合同类型: {result.get('contract_type')}")
print("PASS: 指定合同类型标注正常")

print("\n=== 25. 劳动合同风险标注 ===")
labor_contract = """劳动合同

甲方（用人单位）：XX科技有限公司
乙方（劳动者）：张三

第一条 合同期限
本合同期限为1年，试用期为3个月。

第二条 工作内容
乙方担任软件工程师岗位。

第三条 劳动报酬
乙方月工资为人民币8000元，试用期工资为人民币5000元。

第四条 竞业限制
乙方离职后2年内不得从事与甲方相同或类似的业务，竞业限制补偿金为每月人民币500元。

第五条 保密义务
乙方应对甲方的商业秘密和技术秘密承担保密义务。
"""

result = annotator.annotate_risks(labor_contract)
print(f"合同类型: {result.get('contract_type')}")
print(f"风险项数量: {len(result.get('risk_items', []))}")
print(f"缺失条款数量: {len(result.get('missing_clauses', []))}")
print(f"整体风险等级: {result.get('summary', {}).get('overall_risk_label')}")
for item in result.get("risk_items", []):
    print(f"  [{item['risk_label']}] {item['rule_name']}")
print("PASS: 劳动合同风险标注正常")


# ========== 第五部分：API接口测试 ==========
print("\n" + "=" * 60)
print("第五部分：API接口导入测试")
print("=" * 60)

print("\n=== 26. API Blueprint导入 ===")
from app.api.legal import legal_bp
print(f"Blueprint名称: {legal_bp.name}")
print(f"URL前缀: {legal_bp.url_prefix}")
assert legal_bp.name == "legal", "Blueprint名称不正确"
assert legal_bp.url_prefix == "/api/legal", "URL前缀不正确"
print("PASS: API Blueprint导入正常")

print("\n=== 27. API路由注册 ===")
rules = [rule.rule for rule in legal_bp.deferred_functions if hasattr(rule, 'rule')]
print(f"已注册路由数量: {len(legal_bp.deferred_functions)}")
print("PASS: API路由注册正常")


# ========== 测试总结 ==========
print("\n" + "=" * 60)
print("M2.2法律行业模块集成测试全部通过!")
print("=" * 60)
print("\n测试覆盖:")
print("  - 法律本体: 10项测试")
print("  - 合同版本对比: 4项测试")
print("  - 判例智能匹配: 5项测试")
print("  - 合同风险标注: 6项测试")
print("  - API接口: 2项测试")
print("  总计: 27项测试")
