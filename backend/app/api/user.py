"""
用户管理API模块

本模块提供用户管理相关的HTTP接口。

接口列表：
- GET /: 获取用户列表（管理员）
- POST /: 创建用户（管理员）
- GET /me: 获取当前用户信息
- PUT /me: 更新当前用户信息
- PUT /me/password: 修改密码
- GET /<user_id>: 获取指定用户信息（管理员）
- PUT /<user_id>: 更新指定用户信息（管理员）
- PUT /<user_id>/toggle-active: 启停用户账户（超级管理员）
- PUT /<user_id>/reset-password: 重置用户密码（超级管理员）
"""

from flask import Blueprint, request, jsonify

from app.security.auth import login_required, admin_required, super_admin_required
from app.services.user_service import UserService

user_bp = Blueprint("user", __name__, url_prefix="/api/v1/users")


@user_bp.route("", methods=["GET"])
@admin_required
def list_users():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)

    user_service = UserService()
    result = user_service.list_users(page, per_page)
    return jsonify({"code": 200, "data": result})


@user_bp.route("", methods=["POST"])
@super_admin_required
def create_user():
    data = request.get_json()
    if not data or not data.get("username") or not data.get("password"):
        return jsonify({"code": 400, "message": "用户名和密码不能为空"}), 400

    user_service = UserService()
    result = user_service.create_user_by_admin(
        username=data["username"],
        email=data.get("email", ""),
        password=data["password"],
        role=data.get("role", "user"),
    )
    return jsonify(result), result.get("code", 200)


@user_bp.route("/<user_id>", methods=["GET"])
@login_required
def get_user(user_id):
    user_service = UserService()
    result = user_service.get_user(user_id)
    if result is None:
        return jsonify({"code": 404, "message": "用户不存在"}), 404
    return jsonify({"code": 200, "data": result})


@user_bp.route("/<user_id>", methods=["PUT"])
@login_required
def update_user(user_id):
    user = request.current_user
    if user["user_id"] != user_id and user["role"] not in ("admin", "super_admin"):
        return jsonify({"code": 403, "message": "权限不足"}), 403

    data = request.get_json()
    if not data:
        return jsonify({"code": 400, "message": "更新数据不能为空"}), 400

    user_service = UserService()
    result = user_service.update_user(user_id, **data)
    if result is None:
        return jsonify({"code": 404, "message": "用户不存在"}), 404
    return jsonify({"code": 200, "data": result})


@user_bp.route("/<user_id>/change-password", methods=["POST"])
@login_required
def change_password(user_id):
    user = request.current_user
    if user["user_id"] != user_id:
        return jsonify({"code": 403, "message": "权限不足"}), 403

    data = request.get_json()
    if not data or not data.get("old_password") or not data.get("new_password"):
        return jsonify({"code": 400, "message": "请提供原密码和新密码"}), 400

    user_service = UserService()
    result = user_service.change_password(
        user_id, data["old_password"], data["new_password"]
    )
    return jsonify(result)


@user_bp.route("/<user_id>/reset-password", methods=["POST"])
@super_admin_required
def reset_password(user_id):
    data = request.get_json()
    if not data or not data.get("new_password"):
        return jsonify({"code": 400, "message": "请提供新密码"}), 400

    user_service = UserService()
    result = user_service.reset_password_by_admin(user_id, data["new_password"])
    return jsonify(result)


@user_bp.route("/<user_id>/toggle-active", methods=["POST"])
@super_admin_required
def toggle_user_active(user_id):
    user_service = UserService()
    result = user_service.toggle_user_active(user_id)
    return jsonify(result)


@user_bp.route("/<user_id>/token-usage", methods=["GET"])
@login_required
def get_token_usage(user_id):
    user = request.current_user
    if user["user_id"] != user_id and user["role"] not in ("admin", "super_admin"):
        return jsonify({"code": 403, "message": "权限不足"}), 403

    days = request.args.get("days", 30, type=int)
    user_service = UserService()
    result = user_service.get_token_usage(user_id, days)
    return jsonify({"code": 200, "data": result})
