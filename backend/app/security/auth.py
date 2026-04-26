import jwt
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any, Dict, Optional, Tuple

from flask import current_app, request, jsonify

from app.security.csrf import CSRFProtector
from app.utils.logger import logger


class JWTManager:
    """
    JWT令牌管理器 - 处理令牌的生成、验证和刷新

    安全设计要点：
    1. Access Token短有效期（默认1小时），降低泄露风险
    2. Refresh Token长有效期（默认7天），用于无感刷新
    3. 令牌中包含用户ID和角色信息，避免每次查库
    4. 支持从HttpOnly Cookie和Authorization头两种方式提取Token
    5. 写操作需验证CSRF Token（双重提交Cookie模式）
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
    def extract_token_from_cookie() -> Optional[str]:
        return request.cookies.get("access_token")

    @staticmethod
    def extract_token() -> Optional[str]:
        """
        提取Access Token - 优先从Cookie读取，回退到Authorization头

        Cookie方式：Token存储在HttpOnly Cookie中，前端无需手动管理
        Header方式：兼容旧客户端和SSE流式请求（fetch API无法自动携带Cookie）
        """
        token = JWTManager.extract_token_from_cookie()
        if token:
            return token
        return JWTManager.extract_token_from_header()

    @staticmethod
    def validate_csrf_token() -> bool:
        """
        验证CSRF Token - 双重提交Cookie模式

        验证流程：
        1. 从Cookie中读取csrf_token（格式：token.signature）
        2. 从请求头X-CSRF-Token中读取前端提交的Token
        3. 验证Cookie中的签名是否有效
        4. 比对Cookie中的Token与Header中的Token是否一致

        仅对写操作（POST/PUT/DELETE）进行CSRF验证，GET请求跳过。
        """
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return True

        csrf_cookie = request.cookies.get("csrf_token", "")
        if not csrf_cookie or "." not in csrf_cookie:
            logger.warning("CSRF cookie missing or malformed")
            return False

        token_part, signature_part = csrf_cookie.rsplit(".", 1)

        if not CSRFProtector.validate_token(token_part, signature_part):
            logger.warning("CSRF cookie signature invalid")
            return False

        csrf_header = request.headers.get("X-CSRF-Token", "")
        if not csrf_header:
            logger.warning("CSRF header missing")
            return False

        if not CSRFProtector.validate_token(csrf_header, signature_part):
            logger.warning("CSRF header signature invalid")
            return False

        if token_part != csrf_header.split(".")[0] if "." in csrf_header else csrf_header:
            if token_part != csrf_header:
                logger.warning("CSRF token mismatch between cookie and header")
                return False

        return True

    @staticmethod
    def get_current_user() -> Optional[Dict[str, Any]]:
        token = JWTManager.extract_token()
        if not token:
            return None
        return JWTManager.verify_token(token)


def login_required(f):
    """
    登录验证装饰器

    从Cookie或Authorization头中提取Token，验证其有效性。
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


def csrf_protected(f):
    """
    CSRF验证装饰器 - 对写操作进行CSRF Token校验

    仅对POST/PUT/DELETE等写操作验证CSRF Token。
    GET/HEAD/OPTIONS请求自动跳过验证。
    用于保护非认证相关的写操作接口。
    """

    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not JWTManager.validate_csrf_token():
            return jsonify({"code": 403, "message": "CSRF验证失败"}), 403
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
