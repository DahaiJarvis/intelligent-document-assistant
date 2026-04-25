from flask import Blueprint, request, jsonify

from app.services.user_service import UserService
from app.security.auth import JWTManager, super_admin_required
from app.extensions import limiter

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


@auth_bp.route("/register", methods=["POST"])
@super_admin_required
def register():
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


@auth_bp.route("/login", methods=["POST"])
@limiter.limit("5/minute")
def login():
    data = request.get_json()
    if not data or not data.get("username") or not data.get("password"):
        return jsonify({"code": 400, "message": "用户名和密码不能为空"}), 400

    user_service = UserService()
    result = user_service.login(
        username=data["username"],
        password=data["password"],
    )
    return jsonify(result), result.get("code", 200)


@auth_bp.route("/refresh", methods=["POST"])
def refresh():
    data = request.get_json()
    if not data or not data.get("refresh_token"):
        return jsonify({"code": 400, "message": "Refresh Token不能为空"}), 400

    user_service = UserService()
    result = user_service.refresh_token(data["refresh_token"])
    return jsonify(result), result.get("code", 200)


@auth_bp.route("/me", methods=["GET"])
def get_current_user():
    user = JWTManager.get_current_user()
    if user is None:
        return jsonify({"code": 401, "message": "未登录或登录已过期"}), 401

    user_service = UserService()
    user_data = user_service.get_user(user["user_id"])
    if user_data is None:
        return jsonify({"code": 404, "message": "用户不存在"}), 404
    return jsonify({"code": 200, "data": user_data})
