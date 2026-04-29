"""
跨文档协同与生命周期模块API

提供多文档整合、跨文档关联检索、文档有效期管理、审批工作流等接口。

接口列表：
1. POST /api/collaboration/integrate - 多文档信息整合
2. POST /api/collaboration/extract-fields - 单文档字段提取
3. POST /api/collaboration/compare - 多文档字段对比
4. GET /api/collaboration/templates - 获取字段模板列表
5. GET /api/collaboration/templates/<type>/fields - 获取模板字段定义
6. POST /api/collaboration/related-docs - 跨文档关联检索
7. POST /api/collaboration/multi-doc-query - 多文档联合问答
8. POST /api/collaboration/conflicts - 文档冲突检测
9. GET /api/collaboration/entity-relations - 获取实体关联关系图
10. POST /api/collaboration/expiry/detect - 有效期识别
11. POST /api/collaboration/expiry/batch-detect - 批量有效期识别
12. POST /api/collaboration/expiry/reminders - 生成到期提醒
13. GET /api/collaboration/expiry/doc-types - 获取文档类型列表
14. POST /api/collaboration/approval/flow/create - 创建审批流程
15. POST /api/collaboration/approval/start - 启动审批
16. POST /api/collaboration/approval/action - 处理审批操作
17. GET /api/collaboration/approval/instance/<id> - 获取审批实例
18. GET /api/collaboration/approval/instances - 查询审批实例列表
19. GET /api/collaboration/approval/pending - 获取待审批列表
20. GET /api/collaboration/approval/flows - 获取审批流程模板列表
21. GET /api/collaboration/approval/flows/<id> - 获取审批流程模板详情
22. POST /api/collaboration/approval/cancel - 取消审批
23. POST /api/collaboration/approval/check-timeouts - 检查超时审批
"""

from flask import Blueprint, jsonify, request

from app.core.approval_workflow_engine import ApprovalWorkflowEngine
from app.core.cross_doc_retriever import CrossDocRetriever
from app.core.doc_integration_engine import DocIntegrationEngine
from app.core.doc_lifecycle_manager import DocLifecycleManager
from app.security.auth import login_required
from app.utils.logger import logger

collaboration_bp = Blueprint("collaboration", __name__, url_prefix="/api/collaboration")


# ===== 多文档信息整合接口 =====

@collaboration_bp.route("/integrate", methods=["POST"])
@login_required
def integrate_documents():
    """
    多文档信息整合

    请求体：
    {
        "documents": [
            {"text": "文档内容", "filename": "文件名", "file_type": "pdf", "template_type": "contract"}
        ],
        "template_type": "contract",  // 可选，统一模板类型
        "output_template": null  // 可选，自定义输出模板
    }
    """
    data = request.get_json()
    if not data or "documents" not in data:
        return jsonify({"code": 400, "message": "缺少documents参数"}), 400

    documents = data["documents"]
    template_type = data.get("template_type")
    output_template = data.get("output_template")

    if not isinstance(documents, list) or len(documents) == 0:
        return jsonify({"code": 400, "message": "documents必须为非空数组"}), 400

    engine = DocIntegrationEngine()
    result = engine.integrate_documents(documents, template_type=template_type, output_template=output_template)

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/extract-fields", methods=["POST"])
@login_required
def extract_fields():
    """
    单文档字段提取

    请求体：
    {
        "text": "文档内容",
        "template_type": "contract",  // 可选
        "custom_fields": []  // 可选，自定义字段定义
    }
    """
    data = request.get_json()
    if not data or "text" not in data:
        return jsonify({"code": 400, "message": "缺少text参数"}), 400

    text = data["text"]
    template_type = data.get("template_type")
    custom_fields = data.get("custom_fields")

    engine = DocIntegrationEngine()
    result = engine.extract_fields(text, template_type=template_type, custom_fields=custom_fields)

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/compare", methods=["POST"])
@login_required
def compare_documents():
    """
    多文档字段对比

    请求体：
    {
        "documents": [
            {"text": "文档内容", "filename": "文件名", "template_type": "quotation"}
        ],
        "compare_fields": ["unit_price", "total_price"]  // 可选
    }
    """
    data = request.get_json()
    if not data or "documents" not in data:
        return jsonify({"code": 400, "message": "缺少documents参数"}), 400

    documents = data["documents"]
    compare_fields = data.get("compare_fields")

    if not isinstance(documents, list) or len(documents) < 2:
        return jsonify({"code": 400, "message": "对比至少需要2个文档"}), 400

    engine = DocIntegrationEngine()
    result = engine.compare_documents(documents, compare_fields=compare_fields)

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/templates", methods=["GET"])
@login_required
def get_templates():
    """获取字段模板列表"""
    engine = DocIntegrationEngine()
    result = engine.get_template_types()
    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/templates/<template_type>/fields", methods=["GET"])
@login_required
def get_template_fields(template_type):
    """获取指定模板的字段定义"""
    engine = DocIntegrationEngine()
    result = engine.get_template_fields(template_type)
    if not result:
        return jsonify({"code": 404, "message": f"模板类型不存在: {template_type}"}), 404
    return jsonify({"code": 200, "data": result})


# ===== 跨文档关联检索接口 =====

@collaboration_bp.route("/related-docs", methods=["POST"])
@login_required
def find_related_documents():
    """
    跨文档关联检索

    请求体：
    {
        "document_id": "文档ID",
        "knowledge_base_id": "知识库ID",  // 可选
        "max_hops": 3,  // 可选
        "top_k": 10,  // 可选
        "min_strength": 0.3  // 可选
    }
    """
    data = request.get_json()
    if not data or "document_id" not in data:
        return jsonify({"code": 400, "message": "缺少document_id参数"}), 400

    retriever = CrossDocRetriever()
    result = retriever.find_related_documents(
        document_id=data["document_id"],
        knowledge_base_id=data.get("knowledge_base_id"),
        max_hops=data.get("max_hops", 3),
        top_k=data.get("top_k", 10),
        min_strength=data.get("min_strength", 0.3),
    )

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/multi-doc-query", methods=["POST"])
@login_required
def multi_doc_query():
    """
    多文档联合问答

    请求体：
    {
        "query": "查询问题",
        "knowledge_base_ids": ["kb1", "kb2"],  // 可选
        "max_documents": 5  // 可选
    }
    """
    data = request.get_json()
    if not data or "query" not in data:
        return jsonify({"code": 400, "message": "缺少query参数"}), 400

    retriever = CrossDocRetriever()
    result = retriever.multi_doc_query(
        query=data["query"],
        knowledge_base_ids=data.get("knowledge_base_ids"),
        max_documents=data.get("max_documents", 5),
    )

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/conflicts", methods=["POST"])
@login_required
def detect_conflicts():
    """
    文档冲突检测

    请求体：
    {
        "document_ids": ["doc1", "doc2"],
        "check_fields": ["amount", "date"]  // 可选
    }
    """
    data = request.get_json()
    if not data or "document_ids" not in data:
        return jsonify({"code": 400, "message": "缺少document_ids参数"}), 400

    document_ids = data["document_ids"]
    if not isinstance(document_ids, list) or len(document_ids) < 2:
        return jsonify({"code": 400, "message": "冲突检测至少需要2个文档ID"}), 400

    retriever = CrossDocRetriever()
    result = retriever.detect_conflicts(
        document_ids=document_ids,
        check_fields=data.get("check_fields"),
    )

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/entity-relations", methods=["GET"])
@login_required
def get_entity_relations():
    """
    获取实体关联关系图

    查询参数：
    - entity_name: 实体名称
    - knowledge_base_id: 知识库ID(可选)
    - max_depth: 最大展开深度(可选，默认2)
    """
    entity_name = request.args.get("entity_name")
    if not entity_name:
        return jsonify({"code": 400, "message": "缺少entity_name参数"}), 400

    retriever = CrossDocRetriever()
    result = retriever.get_entity_relations(
        entity_name=entity_name,
        knowledge_base_id=request.args.get("knowledge_base_id"),
        max_depth=int(request.args.get("max_depth", 2)),
    )

    return jsonify({"code": 200, "data": result})


# ===== 文档有效期管理接口 =====

@collaboration_bp.route("/expiry/detect", methods=["POST"])
@login_required
def detect_expiry():
    """
    有效期识别

    请求体：
    {
        "text": "文档内容",
        "doc_type": "contract",  // 可选
        "sign_date": "2024-01-01"  // 可选
    }
    """
    data = request.get_json()
    if not data or "text" not in data:
        return jsonify({"code": 400, "message": "缺少text参数"}), 400

    manager = DocLifecycleManager()
    result = manager.detect_expiry(
        text=data["text"],
        doc_type=data.get("doc_type"),
        sign_date=data.get("sign_date"),
    )

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/expiry/batch-detect", methods=["POST"])
@login_required
def batch_detect_expiry():
    """
    批量有效期识别

    请求体：
    {
        "documents": [
            {"text": "文档内容", "doc_id": "id1", "doc_type": "contract", "sign_date": "2024-01-01"}
        ]
    }
    """
    data = request.get_json()
    if not data or "documents" not in data:
        return jsonify({"code": 400, "message": "缺少documents参数"}), 400

    documents = data["documents"]
    if not isinstance(documents, list) or len(documents) == 0:
        return jsonify({"code": 400, "message": "documents必须为非空数组"}), 400

    manager = DocLifecycleManager()
    result = manager.batch_detect_expiry(documents)

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/expiry/reminders", methods=["POST"])
@login_required
def generate_reminders():
    """
    生成到期提醒

    请求体：
    {
        "documents": [
            {"text": "文档内容", "doc_id": "id1", "doc_type": "contract", "doc_name": "合同名称"}
        ],
        "reminder_days": [30, 15, 7, 3],  // 可选
        "reference_date": "2026-04-29"  // 可选
    }
    """
    data = request.get_json()
    if not data or "documents" not in data:
        return jsonify({"code": 400, "message": "缺少documents参数"}), 400

    manager = DocLifecycleManager()
    result = manager.generate_reminders(
        documents=data["documents"],
        reminder_days=data.get("reminder_days"),
        reference_date=data.get("reference_date"),
    )

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/expiry/doc-types", methods=["GET"])
@login_required
def get_expiry_doc_types():
    """获取文档类型及其有效期配置"""
    manager = DocLifecycleManager()
    result = manager.get_doc_types()
    return jsonify({"code": 200, "data": result})


# ===== 审批工作流接口 =====

@collaboration_bp.route("/approval/flow/create", methods=["POST"])
@login_required
def create_approval_flow():
    """
    创建审批流程模板

    请求体：
    {
        "name": "流程名称",
        "description": "流程描述",
        "flow_type": "serial",
        "steps": [
            {
                "name": "步骤名称",
                "approver_type": "user",
                "approver_ids": ["user1"],
                "min_approvals": 1
            }
        ],
        "timeout_hours": 72,
        "auto_escalation": false
    }
    """
    data = request.get_json()
    if not data or "name" not in data:
        return jsonify({"code": 400, "message": "缺少name参数"}), 400

    engine = ApprovalWorkflowEngine()
    result = engine.create_flow(
        name=data["name"],
        description=data.get("description", ""),
        flow_type=data.get("flow_type", "serial"),
        steps=data.get("steps"),
        timeout_hours=data.get("timeout_hours", 72),
        auto_escalation=data.get("auto_escalation", False),
        escalation_hours=data.get("escalation_hours"),
        created_by=request.current_user.get("id") if hasattr(request, "current_user") else None,
    )

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/approval/start", methods=["POST"])
@login_required
def start_approval():
    """
    启动审批

    请求体：
    {
        "flow_id": "流程模板ID",
        "document_id": "文档ID",
        "document_name": "文档名称",
        "initiator_id": "发起人ID",
        "initiator_name": "发起人名称",
        "variables": {"amount": 500000},
        "comment": "发起备注"
    }
    """
    data = request.get_json()
    if not data or "flow_id" not in data or "document_id" not in data:
        return jsonify({"code": 400, "message": "缺少flow_id或document_id参数"}), 400

    engine = ApprovalWorkflowEngine()
    result = engine.start_approval(
        flow_id=data["flow_id"],
        document_id=data["document_id"],
        document_name=data.get("document_name", ""),
        initiator_id=data.get("initiator_id", ""),
        initiator_name=data.get("initiator_name", ""),
        variables=data.get("variables"),
        comment=data.get("comment"),
    )

    if "error" in result:
        return jsonify({"code": 400, "message": result["error"]}), 400

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/approval/action", methods=["POST"])
@login_required
def process_approval_action():
    """
    处理审批操作

    请求体：
    {
        "instance_id": "审批实例ID",
        "step_id": "步骤ID",
        "action": "approve",
        "approver_id": "审批人ID",
        "approver_name": "审批人名称",
        "comment": "审批意见",
        "transfer_to": "转审目标用户ID"  // action=transfer时
    }
    """
    data = request.get_json()
    required = ["instance_id", "step_id", "action", "approver_id"]
    missing = [f for f in required if f not in data]
    if missing:
        return jsonify({"code": 400, "message": f"缺少参数: {', '.join(missing)}"}), 400

    engine = ApprovalWorkflowEngine()
    result = engine.process_action(
        instance_id=data["instance_id"],
        step_id=data["step_id"],
        action=data["action"],
        approver_id=data["approver_id"],
        approver_name=data.get("approver_name", ""),
        comment=data.get("comment", ""),
        transfer_to=data.get("transfer_to"),
    )

    if result.get("status") == "error":
        return jsonify({"code": 400, "message": result["error"]}), 400

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/approval/instance/<instance_id>", methods=["GET"])
@login_required
def get_approval_instance(instance_id):
    """获取审批实例详情"""
    engine = ApprovalWorkflowEngine()
    result = engine.get_instance(instance_id)
    if not result:
        return jsonify({"code": 404, "message": f"审批实例不存在: {instance_id}"}), 404
    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/approval/instances", methods=["GET"])
@login_required
def list_approval_instances():
    """
    查询审批实例列表

    查询参数：
    - document_id: 按文档ID筛选
    - initiator_id: 按发起人筛选
    - status: 按状态筛选
    - approver_id: 按审批人筛选
    """
    engine = ApprovalWorkflowEngine()
    result = engine.list_instances(
        document_id=request.args.get("document_id"),
        initiator_id=request.args.get("initiator_id"),
        status=request.args.get("status"),
        approver_id=request.args.get("approver_id"),
    )

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/approval/pending", methods=["GET"])
@login_required
def get_pending_approvals():
    """
    获取待审批列表

    查询参数：
    - approver_id: 审批人ID
    """
    approver_id = request.args.get("approver_id")
    if not approver_id:
        return jsonify({"code": 400, "message": "缺少approver_id参数"}), 400

    engine = ApprovalWorkflowEngine()
    result = engine.get_pending_approvals(approver_id)

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/approval/flows", methods=["GET"])
@login_required
def get_approval_flows():
    """获取审批流程模板列表"""
    engine = ApprovalWorkflowEngine()
    result = engine.get_flow_templates()
    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/approval/flows/<flow_id>", methods=["GET"])
@login_required
def get_approval_flow(flow_id):
    """获取审批流程模板详情"""
    engine = ApprovalWorkflowEngine()
    result = engine.get_flow_template(flow_id)
    if not result:
        return jsonify({"code": 404, "message": f"审批流程模板不存在: {flow_id}"}), 404
    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/approval/cancel", methods=["POST"])
@login_required
def cancel_approval():
    """
    取消审批

    请求体：
    {
        "instance_id": "审批实例ID",
        "operator_id": "操作人ID",
        "reason": "取消原因"
    }
    """
    data = request.get_json()
    if not data or "instance_id" not in data or "operator_id" not in data:
        return jsonify({"code": 400, "message": "缺少instance_id或operator_id参数"}), 400

    engine = ApprovalWorkflowEngine()
    result = engine.cancel_instance(
        instance_id=data["instance_id"],
        operator_id=data["operator_id"],
        reason=data.get("reason", ""),
    )

    if result.get("status") == "error":
        return jsonify({"code": 400, "message": result["error"]}), 400

    return jsonify({"code": 200, "data": result})


@collaboration_bp.route("/approval/check-timeouts", methods=["POST"])
@login_required
def check_approval_timeouts():
    """检查超时审批"""
    engine = ApprovalWorkflowEngine()
    result = engine.check_timeouts()
    return jsonify({"code": 200, "data": result})
