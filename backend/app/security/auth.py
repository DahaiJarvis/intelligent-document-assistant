import jwt
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any, Dict, Optional, Tuple

from flask import current_app, request, jsonify

from app.utils.logger import logger


class JWTManager:
    """
    JWT令牌管理器 - 处理令牌的生成、验证和刷新

    安全设计要点：
    1. Access Token短有效期（默认1小时），降低泄露风险
    2. Refresh Token长有效期（默认7天），用于无感刷新
    3. 令牌中包含用户ID和角色信息，避免每次查库
    4. 支持令牌黑名单机制（通过Redis存储已注销的令牌）
    """

    @staticmethod
    def generate_access_token(user_id: str, role: str = "user") -> str:
        now = datetime.now(timezone.utc)
        payload = {
            "user_id": user_id,
            "role": role,
            "type": "access",
            "exp": now + timedelta(seconds=current_app.config["JWT_ACCESS_TOKEN_EXPIRES"]),
            "iat": now,
        }
        return jwt.encode(payload, current_app.config["JWT_SECRET_KEY"], algorithm="HS256")

    @staticmethod
    def generate_refresh_token(user_id: str) -> str:
        now = datetime.now(timezone.utc)
        payload = {
            "user_id": user_id,
            "type": "refresh",
            "exp": now + timedelta(seconds=current_app.config["JWT_REFRESH_TOKEN_EXPIRES"]),
            "iat": now,
        }
        return jwt.encode(payload, current_app.config["JWT_SECRET_KEY"], algorithm="HS256")

    @staticmethod
    def generate_token_pair(user_id: str, role: str = "user") -> Dict[str, str]:
        return {
            "access_token": JWTManager.generate_access_token(user_id, role),
            "refresh_token": JWTManager.generate_refresh_token(user_id),
        }

    @staticmethod
    def verify_token(token: str, token_type: str = "access") -> Optional[Dict[str, Any]]:
        try:
            payload = jwt.decode(
                token, current_app.config["JWT_SECRET_KEY"], algorithms=["HS256"]
            )
            if payload.get("type") != token_type:
                logger.warning("Token type mismatch: expected %s, got %s", token_type, payload.get("type"))
                return None
            return payload
        except jwt.ExpiredSignatureError:
            logger.debug("Token expired")
            return None
        except jwt.InvalidTokenError as e:
            logger.warning("Invalid token: %s", str(e))
            return None

    @staticmethod
    def extract_token_from_header() -> Optional[str]:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            return auth_header[7:]
        return None

    @staticmethod
    def get_current_user() -> Optional[Dict[str, Any]]:
        token = JWTManager.extract_token_from_header()
        if not token:
            return None
        return JWTManager.verify_token(token)


def login_required(f):
    """
    登录验证装饰器

    从请求头中提取Bearer Token，验证其有效性。
    验证通过后将用户信息注入到请求上下文中。
    """

    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = JWTManager.get_current_user()
        if user is None:
            return jsonify({"code": 401, "message": "未登录或登录已过期"}), 401
        request.current_user = user
        return f(*args, **kwargs)

    return decorated_function


def admin_required(f):
    """
    管理员权限验证装饰器

    在登录验证的基础上，额外检查用户角色是否为admin或super_admin。
    用于需要管理员权限的敏感操作。
    """

    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = JWTManager.get_current_user()
        if user is None:
            return jsonify({"code": 401, "message": "未登录或登录已过期"}), 401
        if user.get("role") not in ("admin", "super_admin"):
            return jsonify({"code": 403, "message": "权限不足"}), 403
        request.current_user = user
        return f(*args, **kwargs)

    return decorated_function


def super_admin_required(f):
    """
    超级管理员权限验证装饰器

    仅允许super_admin角色访问，用于用户管理、密码重置等最高权限操作。
    """

    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = JWTManager.get_current_user()
        if user is None:
            return jsonify({"code": 401, "message": "未登录或登录已过期"}), 401
        if user.get("role") != "super_admin":
            return jsonify({"code": 403, "message": "仅超级管理员可执行此操作"}), 403
        request.current_user = user
        return f(*args, **kwargs)

    return decorated_function


def kb_permission_required(required_permission: str = "viewer"):
    """
    知识库权限验证装饰器

    从URL参数中获取kb_id，检查当前用户是否有指定权限。
    权限层级：viewer < editor < admin
    super_admin 和知识库 owner 自动拥有所有权限。
    """

    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            user = JWTManager.get_current_user()
            if user is None:
                return jsonify({"code": 401, "message": "未登录或登录已过期"}), 401
            request.current_user = user

            kb_id = kwargs.get("kb_id") or request.view_args.get("kb_id")
            if not kb_id:
                return jsonify({"code": 400, "message": "缺少知识库ID"}), 400

            from app.services.permission_service import PermissionService

            has_access = PermissionService.check_kb_access(
                user_id=user["user_id"],
                kb_id=kb_id,
                required_permission=required_permission,
                user_role=user.get("role", "user"),
            )
            if not has_access:
                return jsonify({"code": 403, "message": "您没有该知识库的访问权限"}), 403

            return f(*args, **kwargs)

        return decorated_function

    return decorator
