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
