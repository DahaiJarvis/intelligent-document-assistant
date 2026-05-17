"""
管理后台API模块

本模块提供系统管理相关的HTTP接口，需管理员权限。

接口列表：
- GET /departments: 获取部门列表
- POST /departments: 创建部门
- PUT /departments/<id>: 更新部门
- DELETE /departments/<id>: 删除部门
- GET /audit-logs: 获取审计日志
- GET /stats: 获取系统统计信息

权限要求：@admin_required 或 @super_admin_required
"""

from flask import Blueprint, request, jsonify

from app.security.auth import login_required, admin_required, super_admin_required
from app.services.permission_service import DepartmentService, PermissionService
from app.services.audit_service import AuditService

admin_bp = Blueprint("admin", __name__, url_prefix="/api/v1/admin")


@admin_bp.route("/departments", methods=["GET"])
@admin_required
def list_departments():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)
    parent_id = request.args.get("parent_id", None, type=str)

    result = DepartmentService.list_departments(page=page, per_page=per_page, parent_id=parent_id)
    return jsonify({"code": 200, "data": result})


@admin_bp.route("/departments", methods=["POST"])
@super_admin_required
def create_department():
    data = request.get_json()
    if not data or not data.get("name"):
        return jsonify({"code": 400, "message": "部门名称不能为空"}), 400

    user = request.current_user
    result = DepartmentService.create_department(
        name=data["name"],
        description=data.get("description", ""),
        parent_id=data.get("parent_id"),
        manager_id=data.get("manager_id"),
    )

    AuditService.log(
        action="create",
        resource_type="department",
        user_id=user["user_id"],
        username=user.get("username"),
        resource_id=result.get("id"),
        detail={"name": data["name"]},
        ip_address=request.remote_addr,
    )

    return jsonify({"code": 200, "data": result})


@admin_bp.route("/departments/<dept_id>", methods=["GET"])
@admin_required
def get_department(dept_id):
    result = DepartmentService.get_department(dept_id)
    if result is None:
        return jsonify({"code": 404, "message": "部门不存在"}), 404
    return jsonify({"code": 200, "data": result})


@admin_bp.route("/departments/<dept_id>", methods=["PUT"])
@super_admin_required
def update_department(dept_id):
    data = request.get_json()
    if not data:
        return jsonify({"code": 400, "message": "更新数据不能为空"}), 400

    user = request.current_user
    result = DepartmentService.update_department(dept_id, **data)
    if result is None:
        return jsonify({"code": 404, "message": "部门不存在"}), 404

    AuditService.log(
        action="update",
        resource_type="department",
        user_id=user["user_id"],
        username=user.get("username"),
        resource_id=dept_id,
        detail=data,
        ip_address=request.remote_addr,
    )

    return jsonify({"code": 200, "data": result})


@admin_bp.route("/departments/<dept_id>", methods=["DELETE"])
@super_admin_required
def delete_department(dept_id):
    user = request.current_user
    success = DepartmentService.delete_department(dept_id)
    if not success:
        return jsonify({"code": 404, "message": "部门不存在"}), 404

    AuditService.log(
        action="delete",
        resource_type="department",
        user_id=user["user_id"],
        username=user.get("username"),
        resource_id=dept_id,
        ip_address=request.remote_addr,
    )

    return jsonify({"code": 200, "message": "删除成功"})


@admin_bp.route("/departments/<dept_id>/members", methods=["GET"])
@admin_required
def list_department_members(dept_id):
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)

    result = DepartmentService.list_members(dept_id, page, per_page)
    return jsonify({"code": 200, "data": result})


@admin_bp.route("/departments/<dept_id>/members", methods=["POST"])
@super_admin_required
def add_department_member(dept_id):
    data = request.get_json()
    if not data or not data.get("user_id"):
        return jsonify({"code": 400, "message": "用户ID不能为空"}), 400

    user = request.current_user
    success = DepartmentService.add_member(dept_id, data["user_id"])
    if success:
        AuditService.log(
            action="add_member",
            resource_type="department",
            user_id=user["user_id"],
            username=user.get("username"),
            resource_id=dept_id,
            detail={"target_user_id": data["user_id"]},
            ip_address=request.remote_addr,
        )

    return jsonify({"code": 200, "message": "成员添加成功"})


@admin_bp.route("/departments/<dept_id>/members/<user_id>", methods=["DELETE"])
@super_admin_required
def remove_department_member(dept_id, user_id):
    current_user = request.current_user
    success = DepartmentService.remove_member(dept_id, user_id)

    if success:
        AuditService.log(
            action="remove_member",
            resource_type="department",
            user_id=current_user["user_id"],
            username=current_user.get("username"),
            resource_id=dept_id,
            detail={"target_user_id": user_id},
            ip_address=request.remote_addr,
        )

    return jsonify({"code": 200, "message": "成员移除成功"})


@admin_bp.route("/audit-logs", methods=["GET"])
@admin_required
def list_audit_logs():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)
    action = request.args.get("action", None, type=str)
    resource_type = request.args.get("resource_type", None, type=str)
    user_id = request.args.get("user_id", None, type=str)
    start_time = request.args.get("start_time", None, type=str)
    end_time = request.args.get("end_time", None, type=str)

    from datetime import datetime, timezone

    st = None
    et = None
    if start_time:
        try:
            st = datetime.fromisoformat(start_time).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    if end_time:
        try:
            et = datetime.fromisoformat(end_time).replace(tzinfo=timezone.utc)
        except ValueError:
            pass

    result = AuditService.query(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        start_time=st,
        end_time=et,
        page=page,
        per_page=per_page,
    )
    return jsonify({"code": 200, "data": result})


@admin_bp.route("/audit-stats", methods=["GET"])
@admin_required
def get_audit_stats():
    days = request.args.get("days", 7, type=int)
    result = AuditService.get_action_stats(days)
    return jsonify({"code": 200, "data": result})


@admin_bp.route("/knowledge-bases", methods=["GET"])
@admin_required
def admin_list_all_knowledge_bases():
    """管理员查看所有部门的知识库"""
    from app.services.knowledge_base_service import KnowledgeBaseService

    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)
    department_id = request.args.get("department_id", None, type=str)
    access_level = request.args.get("access_level", None, type=str)

    kb_service = KnowledgeBaseService()
    result = kb_service.admin_list_knowledge_bases(
        page=page,
        per_page=per_page,
        department_id=department_id,
        access_level=access_level,
    )
    return jsonify({"code": 200, "data": result})


@admin_bp.route("/knowledge-bases/<kb_id>", methods=["PUT"])
@admin_required
def admin_update_knowledge_base(kb_id):
    """管理员跨部门管理知识库"""
    from app.services.knowledge_base_service import KnowledgeBaseService

    data = request.get_json()
    if not data:
        return jsonify({"code": 400, "message": "更新数据不能为空"}), 400

    user = request.current_user
    kb_service = KnowledgeBaseService()
    result = kb_service.update_knowledge_base(kb_id, **data)
    if result is None:
        return jsonify({"code": 404, "message": "知识库不存在"}), 404

    AuditService.log(
        action="admin_update",
        resource_type="knowledge_base",
        user_id=user["user_id"],
        username=user.get("username"),
        resource_id=kb_id,
        detail=data,
        ip_address=request.remote_addr,
    )

    return jsonify({"code": 200, "data": result})


@admin_bp.route("/knowledge-bases/<kb_id>", methods=["DELETE"])
@admin_required
def admin_delete_knowledge_base(kb_id):
    """管理员删除任意知识库"""
    from app.services.knowledge_base_service import KnowledgeBaseService

    user = request.current_user
    kb_service = KnowledgeBaseService()
    success = kb_service.delete_knowledge_base(kb_id)
    if not success:
        return jsonify({"code": 404, "message": "知识库不存在"}), 404

    AuditService.log(
        action="admin_delete",
        resource_type="knowledge_base",
        user_id=user["user_id"],
        username=user.get("username"),
        resource_id=kb_id,
        ip_address=request.remote_addr,
    )

    return jsonify({"code": 200, "message": "删除成功"})


@admin_bp.route("/user-departments/<user_id>", methods=["GET"])
@admin_required
def get_user_departments(user_id):
    result = DepartmentService.list_user_departments(user_id)
    return jsonify({"code": 200, "data": result})


@admin_bp.route("/user-permissions/<user_id>", methods=["GET"])
@admin_required
def get_user_permissions(user_id):
    result = PermissionService.list_user_permissions(user_id)
    return jsonify({"code": 200, "data": result})


@admin_bp.route("/data-deletion/request", methods=["POST"])
@admin_required
def request_data_deletion():
    """
    创建用户数据删除请求

    GDPR被遗忘权：用户可请求删除其个人数据。
    删除请求需经过冷静期（30天）后才可执行。
    """
    data = request.get_json(silent=True) or {}
    user_id = data.get("user_id", "")
    scope = data.get("scope", "all")

    if not user_id:
        return jsonify({"code": 400, "message": "user_id is required"}), 400

    valid_scopes = ["all", "queries", "conversations", "feedback", "sessions", "audit_logs"]
    if scope not in valid_scopes:
        return jsonify({"code": 400, "message": f"Invalid scope, must be one of: {valid_scopes}"}), 400

    from app.core.user_data_deletion import UserDataDeletionService

    service = UserDataDeletionService()
    request_id = service.request_deletion(user_id=user_id, scope=scope)

    return jsonify({
        "code": 200,
        "data": {
            "request_id": request_id,
            "user_id": user_id,
            "scope": scope,
            "status": "requested",
            "message": "Deletion request created. It will be executable after the cooling period (30 days).",
        },
    })


@admin_bp.route("/data-deletion/<request_id>/status", methods=["GET"])
@admin_required
def get_deletion_status(request_id):
    """查询数据删除请求状态"""
    from app.core.user_data_deletion import UserDataDeletionService

    service = UserDataDeletionService()
    status = service.get_deletion_status(request_id)

    if status.get("status") == "not_found":
        return jsonify({"code": 404, "message": "Request not found"}), 404

    return jsonify({"code": 200, "data": status})


@admin_bp.route("/data-deletion/<request_id>/cancel", methods=["POST"])
@admin_required
def cancel_data_deletion(request_id):
    """取消数据删除请求"""
    from app.core.user_data_deletion import UserDataDeletionService

    service = UserDataDeletionService()
    success = service.cancel_deletion(request_id)

    if success:
        return jsonify({"code": 200, "data": {"request_id": request_id, "status": "cancelled"}})
    else:
        return jsonify({"code": 400, "message": "Cannot cancel this request (not found or already processed)"}), 400


@admin_bp.route("/data-deletion/<request_id>/execute", methods=["POST"])
@super_admin_required
def execute_data_deletion(request_id):
    """
    执行数据删除

    仅超级管理员可执行。需确认冷静期已过。
    """
    from app.core.user_data_deletion import UserDataDeletionService

    service = UserDataDeletionService()
    result = service.execute_deletion(request_id)

    if "error" in result:
        return jsonify({"code": 400, "message": result["error"]}), 400

    return jsonify({"code": 200, "data": result})


@admin_bp.route("/data-deletion/<user_id>/export", methods=["GET"])
@admin_required
def export_user_data(user_id):
    """导出用户数据（GDPR数据可携带权）"""
    from app.core.user_data_deletion import UserDataDeletionService

    service = UserDataDeletionService()
    export_path = service.export_user_data(user_id)

    return jsonify({
        "code": 200,
        "data": {
            "user_id": user_id,
            "export_path": export_path,
            "message": "User data exported successfully",
        },
    })


@admin_bp.route("/data-deletion/<user_id>/pending", methods=["GET"])
@admin_required
def list_pending_deletions(user_id):
    """列出用户的待处理删除请求"""
    from app.core.user_data_deletion import UserDataDeletionService

    service = UserDataDeletionService()
    requests = service.list_pending_requests(user_id)

    return jsonify({"code": 200, "data": {"requests": requests, "total": len(requests)}})


@admin_bp.route("/data-retention/enforce", methods=["POST"])
@super_admin_required
def enforce_data_retention():
    """
    手动执行数据保留策略

    仅超级管理员可执行。根据保留策略删除过期数据。
    """
    from app.core.data_retention import DataRetentionManager

    manager = DataRetentionManager()
    result = manager.enforce_retention()

    total_deleted = sum(result.values())

    return jsonify({
        "code": 200,
        "data": {
            "deleted_by_type": result,
            "total_deleted": total_deleted,
        },
    })


@admin_bp.route("/data-retention/preview", methods=["GET"])
@admin_required
def preview_data_retention():
    """预览数据保留策略执行结果（不实际删除）"""
    from app.core.data_retention import DataRetentionManager

    manager = DataRetentionManager()
    preview = manager.preview_cleanup()

    return jsonify({"code": 200, "data": preview})
