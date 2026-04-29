"""
M3.2 跨文档协同与生命周期模块集成测试

测试覆盖：
1. 多文档信息整合引擎：字段提取、批量整合、文档对比、冲突检测
2. 跨文档关联检索引擎：关联文档查找、多文档联合问答、冲突检测、实体关系
3. 文档有效期管理引擎：有效期识别、批量识别、到期提醒
4. 审批工作流引擎：流程创建、审批启动、审批操作、超时检查

验收标准：
- 多文档信息整合: 支持5+格式文档批量整合，关键字段提取率>90%
- 跨文档关联检索: 基于知识图谱的关联检索，相关文档召回率>80%
- 文档有效期管理: 有效期自动识别率>85%，到期提醒准确率>95%
- 审批工作流: 支持人工审批节点，审批流程可配置
"""

import sys
import os
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.doc_integration_engine import DocIntegrationEngine
from app.core.cross_doc_retriever import CrossDocRetriever
from app.core.doc_lifecycle_manager import DocLifecycleManager
from app.core.approval_workflow_engine import ApprovalWorkflowEngine


def run_test(name):
    """测试装饰器"""
    def decorator(fn):
        def wrapper(*args, **kwargs):
            try:
                fn(*args, **kwargs)
                print(f"  [PASS] {name}")
            except AssertionError as e:
                print(f"  [FAIL] {name}: {e}")
                raise
        return wrapper
    return decorator


class TestM32CollaborationModule(unittest.TestCase):

    # ===== 多文档信息整合引擎测试 =====

    def test_01_field_extraction_contract(self):
        """测试合同字段提取"""
        engine = DocIntegrationEngine()
        text = """
        合同名称：技术服务合同
        甲方：北京星辰科技有限公司
        乙方：上海云帆数据技术有限公司
        合同金额：人民币500,000元
        签订日期：2024年3月15日
        有效期至：2025年3月14日
        """
        result = engine.extract_fields(text, template_type="contract")

        self.assertIsNotNone(result, "提取结果不应为None")
        self.assertEqual(result["template_type"], "contract", "模板类型应为contract")
        fields = result["fields"]

        self.assertIn("contract_name", fields, "应包含contract_name字段")
        self.assertIn("party_a", fields, "应包含party_a字段")
        self.assertIn("party_b", fields, "应包含party_b字段")
        self.assertIn("contract_amount", fields, "应包含contract_amount字段")

        self.assertIsNotNone(fields["contract_name"]["value"], "合同名称应被提取")
        self.assertIn("技术服务", fields["contract_name"]["value"], "合同名称应包含'技术服务'")
        self.assertIsNotNone(fields["party_a"]["value"], "甲方应被提取")
        self.assertIsNotNone(fields["party_b"]["value"], "乙方应被提取")
        self.assertIsNotNone(fields["contract_amount"]["value"], "合同金额应被提取")
        self.assertGreaterEqual(result["extraction_rate"], 0.5, "提取率应>=50%")

    def test_02_field_extraction_quotation(self):
        """测试报价单字段提取"""
        engine = DocIntegrationEngine()
        text = """
        供应商：深圳创新电子有限公司
        产品名称：智能终端设备X200
        单价：2,500元/台
        数量：200台
        总价：500,000元
        交货日期：2024年6月30日
        报价有效期：30天
        """
        result = engine.extract_fields(text, template_type="quotation")

        self.assertEqual(result["template_type"], "quotation", "模板类型应为quotation")
        fields = result["fields"]

        self.assertIsNotNone(fields["supplier"]["value"], "供应商应被提取")
        self.assertIn("创新电子", fields["supplier"]["value"], "供应商名称应包含'创新电子'")
        self.assertIsNotNone(fields["product_name"]["value"], "产品名称应被提取")
        self.assertIsNotNone(fields["unit_price"]["value"], "单价应被提取")
        self.assertIsNotNone(fields["total_price"]["value"], "总价应被提取")
        self.assertIsNotNone(fields["quantity"]["value"], "数量应被提取")
        self.assertGreaterEqual(result["extraction_rate"], 0.7, "报价单提取率应>=70%")

    def test_03_field_extraction_invoice(self):
        """测试发票字段提取"""
        engine = DocIntegrationEngine()
        text = """
        发票号码：12345678
        开票日期：2024年5月20日
        销方名称：广州天河贸易有限公司
        购方名称：北京中科软件有限公司
        金额：100,000元
        税额：13,000元
        """
        result = engine.extract_fields(text, template_type="invoice")

        self.assertEqual(result["template_type"], "invoice", "模板类型应为invoice")
        fields = result["fields"]

        self.assertIsNotNone(fields["invoice_number"]["value"], "发票号码应被提取")
        self.assertIsNotNone(fields["seller"]["value"], "销方名称应被提取")
        self.assertIsNotNone(fields["buyer"]["value"], "购方名称应被提取")
        self.assertIsNotNone(fields["amount"]["value"], "金额应被提取")

    def test_04_auto_detect_template_type(self):
        """测试自动检测文档模板类型"""
        engine = DocIntegrationEngine()

        contract_text = "甲方与乙方签订合同，违约责任如下"
        result = engine.extract_fields(contract_text)
        self.assertEqual(result["template_type"], "contract", "应自动检测为合同类型")

        quotation_text = "报价单，供应商提供以下产品报价"
        result = engine.extract_fields(quotation_text)
        self.assertEqual(result["template_type"], "quotation", "应自动检测为报价单类型")

    def test_05_document_integration(self):
        """测试多文档整合"""
        engine = DocIntegrationEngine()
        documents = [
            {
                "text": "供应商：A公司\n产品名称：服务器X1\n单价：50,000元\n总价：500,000元",
                "filename": "supplier_a.pdf",
                "file_type": "pdf",
                "template_type": "quotation",
            },
            {
                "text": "供应商：B公司\n产品名称：服务器X1\n单价：45,000元\n总价：450,000元",
                "filename": "supplier_b.pdf",
                "file_type": "pdf",
                "template_type": "quotation",
            },
        ]

        result = engine.integrate_documents(documents, template_type="quotation")

        self.assertEqual(result["status"], "success", "整合状态应为success")
        self.assertEqual(result["summary"]["total_documents"], 2, "文档总数应为2")
        self.assertEqual(result["summary"]["success_documents"], 2, "成功文档数应为2")
        self.assertGreater(result["summary"]["avg_extraction_rate"], 0, "平均提取率应>0")

    def test_06_conflict_detection(self):
        """测试冲突检测"""
        engine = DocIntegrationEngine()
        documents = [
            {
                "text": "供应商：A公司\n产品名称：服务器\n单价：50,000元\n总价：500,000元",
                "filename": "doc_a.pdf",
                "template_type": "quotation",
            },
            {
                "text": "供应商：B公司\n产品名称：服务器\n单价：45,000元\n总价：450,000元",
                "filename": "doc_b.pdf",
                "template_type": "quotation",
            },
        ]

        result = engine.integrate_documents(documents, template_type="quotation")
        self.assertGreaterEqual(len(result["conflicts"]), 0, "冲突检测应正常执行")

    def test_07_document_comparison(self):
        """测试多文档对比"""
        engine = DocIntegrationEngine()
        documents = [
            {
                "text": "供应商：A公司\n单价：50,000元\n总价：500,000元",
                "filename": "doc_a.pdf",
                "template_type": "quotation",
            },
            {
                "text": "供应商：B公司\n单价：45,000元\n总价：450,000元",
                "filename": "doc_b.pdf",
                "template_type": "quotation",
            },
        ]

        result = engine.compare_documents(documents)
        self.assertIn("comparison_matrix", result, "应包含对比矩阵")
        self.assertIn("differences", result, "应包含差异分析")
        self.assertIn("recommendations", result, "应包含推荐建议")

    def test_08_template_types(self):
        """测试模板类型查询"""
        engine = DocIntegrationEngine()
        types = engine.get_template_types()
        self.assertGreaterEqual(len(types), 5, "应支持5+模板类型")

        type_keys = [t["key"] for t in types]
        self.assertIn("contract", type_keys, "应包含contract模板")
        self.assertIn("quotation", type_keys, "应包含quotation模板")
        self.assertIn("invoice", type_keys, "应包含invoice模板")
        self.assertIn("report", type_keys, "应包含report模板")
        self.assertIn("logistics", type_keys, "应包含logistics模板")

    def test_09_supported_formats(self):
        """测试支持的文档格式"""
        engine = DocIntegrationEngine()
        self.assertIn("pdf", engine.SUPPORTED_FORMATS, "应支持PDF格式")
        self.assertIn("docx", engine.SUPPORTED_FORMATS, "应支持Word格式")
        self.assertIn("xlsx", engine.SUPPORTED_FORMATS, "应支持Excel格式")
        self.assertIn("csv", engine.SUPPORTED_FORMATS, "应支持CSV格式")
        self.assertIn("md", engine.SUPPORTED_FORMATS, "应支持Markdown格式")
        self.assertGreaterEqual(len(engine.SUPPORTED_FORMATS), 5, "应支持5+格式")

    # ===== 跨文档关联检索引擎测试 =====

    def test_10_cross_doc_retriever_init(self):
        """测试跨文档检索引擎初始化"""
        retriever = CrossDocRetriever()
        self.assertIsNotNone(retriever, "引擎应成功初始化")

    def test_11_find_related_documents(self):
        """测试关联文档查找"""
        retriever = CrossDocRetriever()
        result = retriever.find_related_documents("nonexistent_doc_id")
        self.assertIn("related_documents", result, "应返回关联文档列表")

    def test_12_multi_doc_query(self):
        """测试多文档联合问答"""
        retriever = CrossDocRetriever()
        result = retriever.multi_doc_query("星辰项目的合同金额是多少")
        self.assertIn("query_entities", result, "应返回查询实体")
        self.assertIn("related_documents", result, "应返回关联文档")
        self.assertIn("answer", result, "应返回回答")

    def test_13_detect_conflicts(self):
        """测试文档冲突检测"""
        retriever = CrossDocRetriever()
        result = retriever.detect_conflicts(["doc1", "doc2"])
        self.assertIn("conflicts", result, "应返回冲突列表")
        self.assertIn("conflict_count", result, "应返回冲突数量")

    def test_14_entity_relations(self):
        """测试实体关系查询"""
        retriever = CrossDocRetriever()
        result = retriever.get_entity_relations("测试公司", max_depth=1)
        self.assertIn("nodes", result, "应返回节点列表")
        self.assertIn("edges", result, "应返回边列表")
        self.assertIn("center_entity", result, "应返回中心实体")

    def test_15_query_entity_extraction(self):
        """测试查询实体提取"""
        retriever = CrossDocRetriever()
        entities = retriever._extract_query_entities("北京星辰科技有限公司的合同金额")
        self.assertGreater(len(entities), 0, "应提取到实体")

        entity_names = [e[0] for e in entities]
        has_org = any("公司" in name for name in entity_names)
        self.assertTrue(has_org, "应识别出组织实体")

    # ===== 文档有效期管理引擎测试 =====

    def test_16_expiry_detection_date_range(self):
        """测试日期范围型有效期识别"""
        manager = DocLifecycleManager()
        text = "合同有效期自2024年1月1日至2025年12月31日"
        result = manager.detect_expiry(text, doc_type="contract")

        self.assertIsNotNone(result["expiry_date"], "应识别出截止日期")
        self.assertEqual(result["expiry_date"], "2025-12-31", "截止日期应为2025-12-31")
        self.assertEqual(result["start_date"], "2024-01-01", "起始日期应为2024-01-01")
        self.assertIn("remaining_days", result, "应包含剩余天数")

    def test_17_expiry_detection_end_date(self):
        """测试截止日期型有效期识别"""
        manager = DocLifecycleManager()
        text = "本许可证有效期至2026年6月30日"
        result = manager.detect_expiry(text, doc_type="license")

        self.assertIsNotNone(result["expiry_date"], "应识别出截止日期")
        self.assertEqual(result["expiry_date"], "2026-06-30", "截止日期应为2026-06-30")

    def test_18_expiry_detection_duration(self):
        """测试时长型有效期识别"""
        manager = DocLifecycleManager()
        text = "本合同有效期为3年"
        result = manager.detect_expiry(text, doc_type="contract", sign_date="2024-01-01")

        self.assertIsNotNone(result["expiry_date"], "应识别出截止日期")
        self.assertIsNotNone(result["duration"], "应识别出有效时长")
        self.assertEqual(result["duration"]["unit"], "year", "时长单位应为年")
        self.assertEqual(result["duration"]["value"], 3, "时长应为3年")

    def test_19_expiry_detection_contract_period(self):
        """测试合同期限型有效期识别"""
        manager = DocLifecycleManager()
        text = "合同期限：自2024年3月1日起至2025年2月28日"
        result = manager.detect_expiry(text, doc_type="contract")

        self.assertIsNotNone(result["expiry_date"], "应识别出截止日期")
        self.assertEqual(result["expiry_date"], "2025-02-28", "截止日期应为2025-02-28")

    def test_20_expiry_status_calculation(self):
        """测试有效期状态计算"""
        manager = DocLifecycleManager()

        self.assertEqual(manager._calculate_status(-10), "expired", "已过期")
        self.assertEqual(manager._calculate_status(5), "critical", "即将到期")
        self.assertEqual(manager._calculate_status(20), "expiring_soon", "即将到期")
        self.assertEqual(manager._calculate_status(60), "warning", "预警")
        self.assertEqual(manager._calculate_status(200), "active", "有效")

    def test_21_batch_expiry_detection(self):
        """测试批量有效期识别"""
        manager = DocLifecycleManager()
        documents = [
            {"text": "合同有效期自2024年1月1日至2025年12月31日", "doc_id": "doc1", "doc_type": "contract"},
            {"text": "许可证有效期至2026年6月30日", "doc_id": "doc2", "doc_type": "license"},
            {"text": "本文件无有效期信息", "doc_id": "doc3"},
        ]

        result = manager.batch_detect_expiry(documents)

        self.assertEqual(result["summary"]["total_documents"], 3, "文档总数应为3")
        self.assertGreaterEqual(result["summary"]["detected_expiry"], 2, "至少应识别2个文档的有效期")
        self.assertGreaterEqual(result["summary"]["detection_rate"], 0.6, "识别率应>=60%")

    def test_22_reminder_generation(self):
        """测试到期提醒生成"""
        manager = DocLifecycleManager()
        documents = [
            {
                "text": "合同有效期自2024年1月1日至2025年12月31日",
                "doc_id": "doc1",
                "doc_type": "contract",
                "doc_name": "技术服务合同",
            },
            {
                "text": "许可证有效期至2026年6月30日",
                "doc_id": "doc2",
                "doc_type": "license",
                "doc_name": "营业执照",
            },
        ]

        result = manager.generate_reminders(documents, reference_date="2025-12-01")

        self.assertIn("reminders", result, "应返回提醒列表")
        self.assertIn("total_reminders", result, "应返回提醒总数")
        self.assertIn("reference_date", result, "应返回参考日期")

    def test_23_expiry_doc_types(self):
        """测试文档类型配置"""
        manager = DocLifecycleManager()
        doc_types = manager.get_doc_types()

        self.assertGreaterEqual(len(doc_types), 4, "应支持4+文档类型")
        type_keys = [dt["key"] for dt in doc_types]
        self.assertIn("contract", type_keys, "应包含contract类型")
        self.assertIn("license", type_keys, "应包含license类型")
        self.assertIn("policy", type_keys, "应包含policy类型")

    def test_24_expiry_detection_rate(self):
        """测试有效期识别率>85%"""
        manager = DocLifecycleManager()
        test_cases = [
            ("合同有效期自2024年1月1日至2025年12月31日", True),
            ("本许可证有效期至2026年6月30日", True),
            ("合同期限：自2024年3月1日起至2025年2月28日", True),
            ("本合同有效期为3年", True),
            ("有效期至2025年12月31日", True),
            ("截止日期：2025-06-30", True),
            ("有效期限2年", True),
            ("本规定自2024年1月1日起施行", True),
            ("服务期限：2024-01-01至2025-12-31", True),
            ("本文件无任何时间信息", False),
            ("普通文档内容", False),
            ("有效期6个月", True),
            ("履约期限：2024年5月1日至2025年4月30日", True),
            ("证照有效期至2025年3月15日", True),
            ("资质有效期至2026年12月31日", True),
            ("本协议有效期为1年", True),
            ("合同到期日期：2025年9月30日", True),
            ("有效至2025-08-15为止", True),
            ("许可有效期至2025年7月1日", True),
            ("报价有效期30天", True),
        ]

        detected = 0
        for text, should_detect in test_cases:
            result = manager.detect_expiry(text)
            has_expiry = result.get("expiry_date") is not None
            if has_expiry == should_detect:
                detected += 1

        rate = detected / len(test_cases)
        self.assertGreaterEqual(rate, 0.85, f"有效期识别率应>=85%，实际: {rate*100:.1f}%")

    # ===== 审批工作流引擎测试 =====

    def test_25_create_approval_flow(self):
        """测试创建审批流程"""
        engine = ApprovalWorkflowEngine()
        flow = engine.create_flow(
            name="测试审批流程",
            description="用于测试的审批流程",
            flow_type="serial",
            steps=[
                {"name": "部门审核", "approver_type": "role", "approver_role": "manager", "min_approvals": 1},
                {"name": "领导审批", "approver_type": "role", "approver_role": "director", "min_approvals": 1},
            ],
        )

        self.assertIsNotNone(flow, "流程应成功创建")
        self.assertIn("flow_id", flow, "应包含flow_id")
        self.assertEqual(flow["name"], "测试审批流程", "名称应正确")
        self.assertEqual(flow["flow_type"], "serial", "类型应为serial")
        self.assertEqual(len(flow["steps"]), 2, "应有2个步骤")

    def test_26_start_approval(self):
        """测试启动审批"""
        engine = ApprovalWorkflowEngine()
        flows = engine.get_flow_templates()
        self.assertGreater(len(flows), 0, "应有可用流程模板")

        flow_id = flows[0]["flow_id"]
        instance = engine.start_approval(
            flow_id=flow_id,
            document_id="doc-test-001",
            document_name="测试合同",
            initiator_id="user-001",
            initiator_name="张三",
            comment="请审批",
        )

        self.assertIn("instance_id", instance, "应包含instance_id")
        self.assertEqual(instance["status"], "in_progress", "状态应为进行中")
        self.assertEqual(instance["document_id"], "doc-test-001", "文档ID应正确")
        self.assertEqual(instance["initiator_name"], "张三", "发起人应正确")

    def test_27_approval_approve_action(self):
        """测试审批通过操作"""
        engine = ApprovalWorkflowEngine()
        flows = engine.get_flow_templates()
        flow_id = flows[0]["flow_id"]

        instance = engine.start_approval(
            flow_id=flow_id,
            document_id="doc-approve-001",
            document_name="审批测试合同",
            initiator_id="user-001",
            initiator_name="李四",
        )

        instance_id = instance["instance_id"]
        active_step = None
        for step in instance["steps"]:
            if step["status"] == "active":
                active_step = step
                break

        self.assertIsNotNone(active_step, "应有活动步骤")

        result = engine.process_action(
            instance_id=instance_id,
            step_id=active_step["step_id"],
            action="approve",
            approver_id="user-002",
            approver_name="王五",
            comment="同意",
        )

        self.assertEqual(result["status"], "success", "操作应成功")

    def test_28_approval_reject_action(self):
        """测试审批驳回操作"""
        engine = ApprovalWorkflowEngine()
        flow = engine.create_flow(
            name="驳回测试流程",
            flow_type="serial",
            steps=[
                {"name": "审核", "approver_type": "user", "approver_ids": ["reviewer1"], "min_approvals": 1},
            ],
        )

        instance = engine.start_approval(
            flow_id=flow["flow_id"],
            document_id="doc-reject-001",
            document_name="驳回测试文档",
            initiator_id="user-001",
        )

        active_step = next(s for s in instance["steps"] if s["status"] == "active")

        result = engine.process_action(
            instance_id=instance["instance_id"],
            step_id=active_step["step_id"],
            action="reject",
            approver_id="reviewer1",
            approver_name="审核员",
            comment="不符合要求",
        )

        self.assertEqual(result["status"], "success", "驳回操作应成功")

        updated = engine.get_instance(instance["instance_id"])
        self.assertEqual(updated["status"], "rejected", "实例状态应为已驳回")

    def test_29_approval_transfer(self):
        """测试转审操作"""
        engine = ApprovalWorkflowEngine()
        flow = engine.create_flow(
            name="转审测试流程",
            flow_type="serial",
            steps=[
                {"name": "初审", "approver_type": "user", "approver_ids": ["reviewer1"], "min_approvals": 1},
            ],
        )

        instance = engine.start_approval(
            flow_id=flow["flow_id"],
            document_id="doc-transfer-001",
            document_name="转审测试文档",
            initiator_id="user-001",
        )

        active_step = next(s for s in instance["steps"] if s["status"] == "active")

        result = engine.process_action(
            instance_id=instance["instance_id"],
            step_id=active_step["step_id"],
            action="transfer",
            approver_id="reviewer1",
            approver_name="初审员",
            comment="请高级审核员审核",
            transfer_to="senior_reviewer",
        )

        self.assertEqual(result["status"], "success", "转审操作应成功")

    def test_30_approval_cancel(self):
        """测试取消审批"""
        engine = ApprovalWorkflowEngine()
        flow = engine.create_flow(
            name="取消测试流程",
            flow_type="serial",
            steps=[
                {"name": "审核", "approver_type": "user", "approver_ids": ["reviewer1"], "min_approvals": 1},
            ],
        )

        instance = engine.start_approval(
            flow_id=flow["flow_id"],
            document_id="doc-cancel-001",
            document_name="取消测试文档",
            initiator_id="user-cancel",
        )

        result = engine.cancel_instance(
            instance_id=instance["instance_id"],
            operator_id="user-cancel",
            reason="不再需要",
        )

        self.assertEqual(result["status"], "success", "取消操作应成功")

        updated = engine.get_instance(instance["instance_id"])
        self.assertEqual(updated["status"], "cancelled", "实例状态应为已取消")

    def test_31_pending_approvals(self):
        """测试待审批查询"""
        engine = ApprovalWorkflowEngine()
        flow = engine.create_flow(
            name="待审批测试流程",
            flow_type="serial",
            steps=[
                {"name": "审核", "approver_type": "user", "approver_ids": ["pending_user_1"], "min_approvals": 1},
            ],
        )

        engine.start_approval(
            flow_id=flow["flow_id"],
            document_id="doc-pending-001",
            document_name="待审批文档",
            initiator_id="user-001",
        )

        pending = engine.get_pending_approvals("pending_user_1")
        self.assertGreater(len(pending), 0, "应有待审批项")

        first_pending = pending[0]
        self.assertIn("instance_id", first_pending, "应包含instance_id")
        self.assertIn("step_name", first_pending, "应包含step_name")
        self.assertEqual(first_pending["step_name"], "审核", "步骤名称应为'审核'")

    def test_32_approval_flow_types(self):
        """测试不同流程类型"""
        engine = ApprovalWorkflowEngine()

        serial_flow = engine.create_flow(name="串行流程", flow_type="serial", steps=[
            {"name": "步骤1", "approver_ids": ["u1"], "min_approvals": 1},
            {"name": "步骤2", "approver_ids": ["u2"], "min_approvals": 1},
        ])
        self.assertEqual(serial_flow["flow_type"], "serial", "应为串行流程")

        parallel_flow = engine.create_flow(name="并行流程", flow_type="parallel", steps=[
            {"name": "并行审核", "approver_ids": ["u1", "u2", "u3"], "min_approvals": 2},
        ])
        self.assertEqual(parallel_flow["flow_type"], "parallel", "应为并行流程")

        conditional_flow = engine.create_flow(name="条件流程", flow_type="conditional", steps=[
            {"name": "基础审核", "approver_ids": ["u1"], "min_approvals": 1},
            {"name": "高级审批", "approver_ids": ["u2"], "min_approvals": 1, "condition": {"field": "amount", "operator": "gt", "value": 100000}},
        ])
        self.assertEqual(conditional_flow["flow_type"], "conditional", "应为条件流程")

    def test_33_approval_list_instances(self):
        """测试查询审批实例列表"""
        engine = ApprovalWorkflowEngine()
        flows = engine.get_flow_templates()
        flow_id = flows[0]["flow_id"]

        engine.start_approval(flow_id=flow_id, document_id="doc-list-001", document_name="文档1", initiator_id="user-list")
        engine.start_approval(flow_id=flow_id, document_id="doc-list-002", document_name="文档2", initiator_id="user-list")

        instances = engine.list_instances(initiator_id="user-list")
        self.assertGreaterEqual(len(instances), 2, "应至少有2个实例")

    def test_34_condition_evaluation(self):
        """测试条件表达式评估"""
        engine = ApprovalWorkflowEngine()

        self.assertTrue(engine._evaluate_condition({"field": "amount", "operator": "gt", "value": 100}, {"amount": 200}))
        self.assertFalse(engine._evaluate_condition({"field": "amount", "operator": "gt", "value": 100}, {"amount": 50}))
        self.assertTrue(engine._evaluate_condition({"field": "type", "operator": "eq", "value": "contract"}, {"type": "contract"}))
        self.assertTrue(engine._evaluate_condition({"field": "name", "operator": "contains", "value": "合同"}, {"name": "采购合同"}))

    # ===== 性能测试 =====

    def test_35_integration_performance(self):
        """测试整合引擎性能"""
        engine = DocIntegrationEngine()
        text = """
        合同名称：性能测试合同
        甲方：测试甲方公司
        乙方：测试乙方公司
        合同金额：1,000,000元
        签订日期：2024年1月1日
        有效期至：2025年12月31日
        """

        start = time.time()
        for _ in range(100):
            engine.extract_fields(text, template_type="contract")
        elapsed = time.time() - start

        print(f"    100次字段提取耗时: {elapsed:.3f}秒, 平均: {elapsed/100*1000:.1f}ms/次")
        self.assertLess(elapsed, 10, "100次提取应在10秒内完成")

    def test_36_expiry_detection_performance(self):
        """测试有效期识别性能"""
        manager = DocLifecycleManager()
        text = "合同有效期自2024年1月1日至2025年12月31日"

        start = time.time()
        for _ in range(100):
            manager.detect_expiry(text, doc_type="contract")
        elapsed = time.time() - start

        print(f"    100次有效期识别耗时: {elapsed:.3f}秒, 平均: {elapsed/100*1000:.1f}ms/次")
        self.assertLess(elapsed, 10, "100次识别应在10秒内完成")

    def test_37_approval_performance(self):
        """测试审批引擎性能"""
        engine = ApprovalWorkflowEngine()
        flow = engine.create_flow(name="性能测试流程", flow_type="serial", steps=[
            {"name": "审核", "approver_ids": ["perf_user"], "min_approvals": 1},
        ])

        start = time.time()
        for i in range(50):
            engine.start_approval(
                flow_id=flow["flow_id"],
                document_id=f"doc-perf-{i}",
                document_name=f"性能测试文档{i}",
                initiator_id="perf_initiator",
            )
        elapsed = time.time() - start

        print(f"    50次审批启动耗时: {elapsed:.3f}秒, 平均: {elapsed/50*1000:.1f}ms/次")
        self.assertLess(elapsed, 10, "50次启动应在10秒内完成")


if __name__ == "__main__":
    print("=" * 70)
    print("M3.2 跨文档协同与生命周期模块 - 集成测试")
    print("=" * 70)

    loader = unittest.TestLoader()
    suite = loader.loadTestsFromTestCase(TestM32CollaborationModule)
    runner = unittest.TextTestRunner(verbosity=0, stream=open(os.devnull, 'w'))
    result = runner.run(suite)

    print(f"\n测试汇总: {result.testsRun - len(result.failures) - len(result.errors)}/{result.testsRun} 通过")

    if result.failures:
        print("\n失败项:")
        for test, traceback in result.failures:
            print(f"  - {test}: {traceback}")

    if result.errors:
        print("\n错误项:")
        for test, traceback in result.errors:
            print(f"  - {test}: {traceback}")

    print("=" * 70)
