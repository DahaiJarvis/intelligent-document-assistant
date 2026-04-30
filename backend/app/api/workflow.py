"""
工作流API - 工作流的CRUD和执行接口

提供功能：
    1. 工作流的创建、查询、更新、删除
    2. 工作流执行（同步）
    3. 工作流执行历史查询
"""

import json
from datetime import datetime, timezone

from flask import Blueprint, jsonify, request

from app.extensions import db
from app.models.workflow import Workflow, WorkflowExecution
from app.security.auth import login_required
from app.core.workflow_engine import WorkflowEngine
from app.utils.logger import logger

workflow_bp = Blueprint("workflow", __name__, url_prefix="/api/v1/workflows")


@workflow_bp.route("", methods=["GET"])
@login_required
def list_workflows():
    """获取工作流列表"""
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)

    pagination = Workflow.query.order_by(Workflow.updated_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )

    return jsonify({
        "code": 200,
        "data": {
            "workflows": [w.to_dict() for w in pagination.items],
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
        },
    })


@workflow_bp.route("", methods=["POST"])
@login_required
def create_workflow():
    """创建工作流"""
    data = request.get_json()
    if not data or not data.get("name"):
        return jsonify({"code": 400, "message": "工作流名称不能为空"}), 400

    from flask import g

    workflow = Workflow(
        name=data["name"],
        description=data.get("description", ""),
        graph_data=json.dumps(data.get("graph_data", {}), ensure_ascii=False),
        created_by=g.current_user.id if hasattr(g, "current_user") else None,
    )

    db.session.add(workflow)
    db.session.commit()

    logger.info("Workflow created: %s (%s)", workflow.name, workflow.id)
    return jsonify({"code": 200, "data": workflow.to_dict()})


@workflow_bp.route("/<workflow_id>", methods=["GET"])
@login_required
def get_workflow(workflow_id: str):
    """获取工作流详情"""
    workflow = Workflow.query.get(workflow_id)
    if not workflow:
        return jsonify({"code": 404, "message": "工作流不存在"}), 404

    return jsonify({"code": 200, "data": workflow.to_dict()})


@workflow_bp.route("/<workflow_id>", methods=["PUT"])
@login_required
def update_workflow(workflow_id: str):
    """更新工作流"""
    workflow = Workflow.query.get(workflow_id)
    if not workflow:
        return jsonify({"code": 404, "message": "工作流不存在"}), 404

    data = request.get_json()
    if not data:
        return jsonify({"code": 400, "message": "请求数据不能为空"}), 400

    if "name" in data:
        workflow.name = data["name"]
    if "description" in data:
        workflow.description = data["description"]
    if "graph_data" in data:
        workflow.graph_data = json.dumps(data["graph_data"], ensure_ascii=False)
        workflow.version += 1
    if "is_active" in data:
        workflow.is_active = data["is_active"]

    workflow.updated_at = datetime.now(timezone.utc)
    db.session.commit()

    logger.info("Workflow updated: %s (%s)", workflow.name, workflow.id)
    return jsonify({"code": 200, "data": workflow.to_dict()})


@workflow_bp.route("/<workflow_id>", methods=["DELETE"])
@login_required
def delete_workflow(workflow_id: str):
    """删除工作流"""
    workflow = Workflow.query.get(workflow_id)
    if not workflow:
        return jsonify({"code": 404, "message": "工作流不存在"}), 404

    WorkflowExecution.query.filter_by(workflow_id=workflow_id).delete()
    db.session.delete(workflow)
    db.session.commit()

    logger.info("Workflow deleted: %s (%s)", workflow.name, workflow.id)
    return jsonify({"code": 200, "message": "删除成功"})


@workflow_bp.route("/<workflow_id>/execute", methods=["POST"])
@login_required
def execute_workflow(workflow_id: str):
    """
    执行工作流

    请求体：
    {
        "input": {"query": "用户问题", ...}
    }
    """
    workflow = Workflow.query.get(workflow_id)
    if not workflow:
        return jsonify({"code": 404, "message": "工作流不存在"}), 404

    if not workflow.is_active:
        return jsonify({"code": 400, "message": "工作流未激活"}), 400

    data = request.get_json() or {}
    input_data = data.get("input", {})

    graph_data = json.loads(workflow.graph_data) if workflow.graph_data else {}

    execution = WorkflowExecution(
        workflow_id=workflow_id,
        status="running",
        input_data=json.dumps(input_data, ensure_ascii=False),
        started_at=datetime.now(timezone.utc),
    )
    db.session.add(execution)
    db.session.commit()

    try:
        result = WorkflowEngine.execute(graph_data, input_data)

        execution.status = result["status"]
        execution.output_data = json.dumps(
            result.get("output", {}), ensure_ascii=False
        )
        execution.execution_log = json.dumps(
            result.get("log", []), ensure_ascii=False
        )
        execution.completed_at = datetime.now(timezone.utc)

        if result["status"] == "error":
            execution.error_message = result.get("error", "")

        db.session.commit()

        return jsonify({
            "code": 200,
            "data": {
                "execution_id": execution.id,
                "status": result["status"],
                "output": result.get("output", {}),
                "log": result.get("log", []),
                "error": result.get("error", ""),
            },
        })

    except Exception as e:
        execution.status = "error"
        execution.error_message = str(e)
        execution.completed_at = datetime.now(timezone.utc)
        db.session.commit()

        logger.error("Workflow execution failed: %s", str(e))
        return jsonify({"code": 500, "message": f"工作流执行失败: {str(e)}"}), 500


@workflow_bp.route("/<workflow_id>/executions", methods=["GET"])
@login_required
def list_executions(workflow_id: str):
    """获取工作流执行历史"""
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)

    pagination = (
        WorkflowExecution.query.filter_by(workflow_id=workflow_id)
        .order_by(WorkflowExecution.created_at.desc())
        .paginate(page=page, per_page=per_page, error_out=False)
    )

    return jsonify({
        "code": 200,
        "data": {
            "executions": [e.to_dict() for e in pagination.items],
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
        },
    })


@workflow_bp.route("/node-types", methods=["GET"])
@login_required
def get_node_types():
    """获取可用节点类型列表"""
    node_types = [
        {
            "type": "start",
            "label": "开始",
            "category": "flow",
            "description": "工作流起始节点",
            "inputs": [],
            "outputs": ["default"],
            "configurable": False,
        },
        {
            "type": "end",
            "label": "结束",
            "category": "flow",
            "description": "工作流结束节点",
            "inputs": ["default"],
            "outputs": [],
            "configurable": False,
        },
        {
            "type": "llm",
            "label": "LLM调用",
            "category": "ai",
            "description": "调用大语言模型生成回答",
            "inputs": ["default"],
            "outputs": ["default"],
            "configurable": True,
            "config_fields": [
                {"key": "prompt_template", "label": "提示词模板", "type": "textarea", "default": "{{input}}"},
                {"key": "model", "label": "模型", "type": "select", "options": ["qwen-plus", "qwen-turbo", "gpt-4"], "default": ""},
                {"key": "temperature", "label": "温度", "type": "slider", "min": 0, "max": 1, "step": 0.1, "default": 0.7},
                {"key": "max_tokens", "label": "最大Token数", "type": "number", "default": 2000},
            ],
        },
        {
            "type": "retrieval",
            "label": "知识检索",
            "category": "retrieval",
            "description": "从知识库检索相关文档",
            "inputs": ["default"],
            "outputs": ["default"],
            "configurable": True,
            "config_fields": [
                {"key": "knowledge_base_id", "label": "知识库ID", "type": "text", "default": ""},
                {"key": "top_k", "label": "返回数量", "type": "number", "default": 5},
                {"key": "score_threshold", "label": "相似度阈值", "type": "slider", "min": 0, "max": 1, "step": 0.05, "default": 0.5},
            ],
        },
        {
            "type": "condition",
            "label": "条件分支",
            "category": "logic",
            "description": "根据条件选择执行路径",
            "inputs": ["default"],
            "outputs": ["true", "false"],
            "configurable": True,
            "config_fields": [
                {"key": "conditions", "label": "条件列表", "type": "conditions", "default": []},
                {"key": "default_branch", "label": "默认分支", "type": "text", "default": "false"},
            ],
        },
        {
            "type": "transform",
            "label": "数据转换",
            "category": "utility",
            "description": "对数据进行格式转换",
            "inputs": ["default"],
            "outputs": ["default"],
            "configurable": True,
            "config_fields": [
                {"key": "transform_type", "label": "转换类型", "type": "select", "options": ["merge", "extract", "template"], "default": "merge"},
                {"key": "fields", "label": "提取字段", "type": "tags", "default": []},
                {"key": "template", "label": "输出模板", "type": "textarea", "default": ""},
            ],
        },
    ]

    return jsonify({"code": 200, "data": node_types})
