"""
认证与授权模块

本模块实现JWT认证、平台OIDC集成和API权限控制。

核心组件：
1. JWTManager: JWT令牌管理（生成、验证、刷新）
   - 双Token机制：Access Token（短期）+ Refresh Token（长期）
   - RS256非对称签名：私钥签发，公钥验证

2. JWKSManager: JWKS公钥管理器
   - 从主平台JWKS Endpoint动态获取公钥
   - 缓存公钥避免频繁请求

3. 平台OIDC集成：
   - 支持主平台（如飞书）签发的JWT Token直接鉴权
   - 自动映射平台角色到本地角色
   - 首次登录自动创建本地用户

4. 权限装饰器：
   - @login_required: 要求登录
   - @admin_required: 要求管理员权限
   - @super_admin_required: 要求超级管理员权限

安全措施：
- HttpOnly Cookie存储Token，防止XSS窃取
- CSRF Token双重提交验证
- 登录失败次数限制和账户锁定
"""

import os
import time
import jwt
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any, Dict, List, Optional, Tuple

import requests
from flask import current_app, request, jsonify

from app.security.csrf import CSRFProtector
from app.utils.logger import logger


def _get_platform_jwt_public_key() -> str:
    """延迟获取平台JWT RSA公钥

    优先从Flask应用配置读取（Config类已加载），
    回退到环境变量（支持dotenv动态加载）。
    避免模块导入时环境变量尚未加载的问题。
    """
    try:
        from flask import current_app
        key = current_app.config.get("PLATFORM_JWT_PUBLIC_KEY", "")
        if key:
            return key
    except RuntimeError:
        pass
    return os.environ.get("PLATFORM_JWT_PUBLIC_KEY", "")


PLATFORM_JWT_ISSUER = os.environ.get("PLATFORM_JWT_ISSUER", "multi-agent-platform")
"""平台JWT签发者标识，验证Token的iss字段，防止Token跨系统滥用"""

PLATFORM_JWT_AUDIENCE = os.environ.get("PLATFORM_JWT_AUDIENCE", "ida-service")
"""平台JWT受众标识，验证Token的aud字段，确保Token是签发给本系统的"""

PLATFORM_ROLE_MAPPING = {
    "admin": "super_admin",
    "manager": "admin",
    "employee": "user",
    "hr_specialist": "user",
    "finance": "user",
    "viewer": "viewer",
    "platform_admin": "super_admin",
    "platform_user": "user",
    "platform_viewer": "viewer",
}
"""平台角色到本地角色的映射表

包含新旧两种角色映射：
- 新映射（无platform_前缀）：与主平台OIDC Token中的角色对齐
- 旧映射（platform_前缀）：兼容legacy模式下的映射Token
"""


class JWKSManager:
    """
    JWKS公钥管理器 - 从主平台JWKS Endpoint动态获取公钥

    工作流程：
    1. 首次请求时从JWKS Endpoint拉取公钥集合
    2. 根据Token头部的kid字段匹配对应的公钥
    3. 缓存JWKS响应，避免频繁网络请求
    4. 缓存过期后自动刷新，支持主平台密钥轮换

    安全设计：
    - 使用HTTPS获取JWKS（生产环境强制）
    - 缓存TTL可配置，默认3600秒
    - 网络异常时使用缓存的旧数据，避免服务中断
    """

    _jwks_cache: Dict[str, Any] = {}
    _cache_timestamp: float = 0.0

    @classmethod
    def get_public_key(cls, kid: str) -> Optional[str]:
        """根据kid获取对应的RSA公钥（PEM格式）

        优先从缓存读取，缓存过期则从JWKS Endpoint重新拉取。

        Args:
            kid: JWT头部中的Key ID，用于匹配JWKS中的公钥

        Returns:
            PEM格式的RSA公钥字符串，未找到返回None
        """
        jwks = cls._get_jwks()
        if not jwks:
            return None

        for key_data in jwks.get("keys", []):
            if key_data.get("kid") == kid:
                return cls._jwk_to_pem(key_data)

        logger.warning("JWKS中未找到kid=%s对应的公钥", kid)
        return None

    @classmethod
    def _get_jwks(cls) -> Optional[Dict[str, Any]]:
        """获取JWKS（JSON Web Key Set）

        优先从缓存读取，缓存过期则从JWKS Endpoint拉取。
        网络异常时返回缓存的旧数据，保证服务可用性。

        Returns:
            JWKS字典，包含keys列表
        """
        now = time.time()
        cache_ttl = 3600
        try:
            cache_ttl = current_app.config.get("PLATFORM_JWKS_CACHE_TTL", 3600)
        except RuntimeError:
            pass

        if cls._jwks_cache and (now - cls._cache_timestamp) < cache_ttl:
            return cls._jwks_cache

        jwks_uri = ""
        try:
            jwks_uri = current_app.config.get("PLATFORM_JWKS_URI", "")
        except RuntimeError:
            pass

        if not jwks_uri:
            return cls._jwks_cache or None

        try:
            resp = requests.get(jwks_uri, timeout=10)
            resp.raise_for_status()
            cls._jwks_cache = resp.json()
            cls._cache_timestamp = now
            logger.info("JWKS刷新成功，共%d个公钥", len(cls._jwks_cache.get("keys", [])))
            return cls._jwks_cache
        except requests.RequestException as e:
            logger.warning("JWKS获取失败: %s，使用缓存数据", str(e))
            return cls._jwks_cache or None

    @classmethod
    def _jwk_to_pem(cls, jwk_data: Dict[str, Any]) -> Optional[str]:
        """将JWK格式的RSA公钥转换为PEM格式

        支持RS256算法的RSA公钥，从JWK的n和e参数重建公钥。

        Args:
            jwk_data: JWK格式的公钥数据，包含n、e、kty等字段

        Returns:
            PEM格式的RSA公钥字符串，转换失败返回None
        """
        try:
            if jwk_data.get("kty") != "RSA":
                logger.warning("JWK类型不是RSA: %s", jwk_data.get("kty"))
                return None

            import base64

            n_bytes = cls._base64url_decode(jwk_data["n"])
            e_bytes = cls._base64url_decode(jwk_data["e"])

            from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
            from cryptography.hazmat.primitives import serialization

            n_int = int.from_bytes(n_bytes, byteorder="big")
            e_int = int.from_bytes(e_bytes, byteorder="big")

            public_numbers = RSAPublicNumbers(e_int, n_int)
            public_key = public_numbers.public_key()

            pem = public_key.public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            return pem.decode("utf-8")
        except Exception as e:
            logger.error("JWK转PEM失败: %s", str(e))
            return None

    @staticmethod
    def _base64url_decode(data: str) -> bytes:
        """Base64URL解码（JWK规范使用Base64URL编码）

        补齐Base64填充字符后解码。

        Args:
            data: Base64URL编码的字符串

        Returns:
            解码后的字节串
        """
        import base64
        padding = 4 - len(data) % 4
        if padding != 4:
            data += "=" * padding
        return base64.urlsafe_b64decode(data)

    @classmethod
    def clear_cache(cls):
        """清除JWKS缓存，用于测试或强制刷新"""
        cls._jwks_cache = {}
        cls._cache_timestamp = 0.0


class JWTManager:
    """
    JWT令牌管理器 - 处理令牌的生成、验证和刷新

    安全设计要点：
    1. 全部使用RS256非对称密钥算法，私钥签发、公钥验证
    2. Access Token短有效期（默认1小时），降低泄露风险
    3. Refresh Token长有效期（默认7天），用于无感刷新
    4. 令牌中包含用户ID和角色信息，避免每次查库
    5. 支持从HttpOnly Cookie和Authorization头两种方式提取Token
    6. 写操作需验证CSRF Token（双重提交Cookie模式）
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
        return jwt.encode(payload, current_app.config["JWT_PRIVATE_KEY"], algorithm="RS256")

    @staticmethod
    def generate_refresh_token(user_id: str) -> str:
        now = datetime.now(timezone.utc)
        payload = {
            "user_id": user_id,
            "type": "refresh",
            "exp": now + timedelta(seconds=current_app.config["JWT_REFRESH_TOKEN_EXPIRES"]),
            "iat": now,
        }
        return jwt.encode(payload, current_app.config["JWT_PRIVATE_KEY"], algorithm="RS256")

    @staticmethod
    def generate_token_pair(user_id: str, role: str = "user") -> Dict[str, str]:
        return {
            "access_token": JWTManager.generate_access_token(user_id, role),
            "refresh_token": JWTManager.generate_refresh_token(user_id),
        }

    @staticmethod
    def verify_token(token: str, token_type: str = "access") -> Optional[Dict[str, Any]]:
        """验证JWT Token - 先尝试本地验证，再尝试平台Token验证"""
        payload = JWTManager._verify_local_jwt(token, token_type)
        if payload:
            return payload

        payload = JWTManager._verify_platform_jwt(token)
        if payload:
            return payload

        return None

    @staticmethod
    def _verify_local_jwt(token: str, token_type: str = "access") -> Optional[Dict[str, Any]]:
        """本地JWT验证（RS256算法）

        使用RSA公钥验证本地签发的Token签名。
        """
        try:
            payload = jwt.decode(
                token, current_app.config["JWT_PUBLIC_KEY"], algorithms=["RS256"]
            )
            if payload.get("type") != token_type:
                logger.warning("Token type mismatch: expected %s, got %s", token_type, payload.get("type"))
                return None
            return payload
        except jwt.ExpiredSignatureError:
            logger.debug("Local token expired")
            return None
        except jwt.InvalidTokenError as e:
            logger.debug("Local token invalid: %s", str(e))
            return None

    @staticmethod
    def _verify_platform_jwt(token: str) -> Optional[Dict[str, Any]]:
        """平台OIDC Token验证（RS256算法）

        支持两种公钥获取方式：
        1. JWKS动态获取：从主平台JWKS Endpoint获取公钥（优先）
        2. 静态公钥：从环境变量/配置文件读取公钥（fallback）

        验证流程：
        1. 解码Token头部获取kid
        2. 优先通过JWKS获取公钥
        3. JWKS不可用时回退到静态公钥
        4. 验证签名、aud(受众)、iss(签发者)
        5. 构建本地用户信息（自动注册/关联平台用户）
        """
        public_key = None
        kid = None

        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
        except jwt.InvalidTokenError:
            pass

        if kid:
            public_key = JWKSManager.get_public_key(kid)
            if public_key:
                logger.debug("通过JWKS获取公钥成功，kid=%s", kid)

        if not public_key:
            public_key = _get_platform_jwt_public_key()
            if public_key:
                logger.debug("使用静态公钥验证平台Token")

        if not public_key:
            logger.debug("无可用公钥验证平台Token")
            return None

        try:
            payload = jwt.decode(
                token,
                public_key,
                algorithms=["RS256"],
                audience=PLATFORM_JWT_AUDIENCE,
                issuer=PLATFORM_JWT_ISSUER,
            )
            return JWTManager._build_platform_payload(payload)
        except jwt.ExpiredSignatureError:
            logger.debug("平台Token已过期")
            return None
        except jwt.InvalidTokenError as e:
            logger.debug("平台Token无效: %s", str(e))
            return None

    @staticmethod
    def _build_platform_payload(payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """从平台Token的payload构建本地用户信息

        改造要点：
        1. 不再添加platform_前缀，直接使用sub作为platform_uid
        2. 通过UserService自动注册/关联平台用户，获取IDA内部UUID
        3. user_id使用IDA内部UUID，确保与知识库owner_id匹配
        4. 保留platform_uid和platform_role用于追踪

        角色提取逻辑：
        - 优先读取roles字段（数组，OIDC标准），取第一个角色
        - 回退到role字段（字符串，兼容旧格式）
        - 都不存在时默认为employee

        Args:
            payload: 平台Token解码后的payload

        Returns:
            本地用户信息字典，或None（缺少sub字段时）
        """
        roles_list = payload.get("roles")
        if isinstance(roles_list, list) and roles_list:
            platform_role = roles_list[0]
        else:
            platform_role = payload.get("role", "employee")

        mapped_role = PLATFORM_ROLE_MAPPING.get(platform_role, "user")

        sub = payload.get("sub")
        if not sub:
            logger.warning("平台Token缺少sub字段")
            return None

        try:
            from app.services.user_service import UserService
            user = UserService.get_or_create_by_platform_uid(sub, mapped_role)
            return {
                "user_id": user.id,
                "role": user.role,
                "type": "access",
                "source": "platform_proxy",
                "platform_uid": sub,
                "platform_role": platform_role,
            }
        except Exception as e:
            logger.error("平台用户自动注册/关联失败: %s", str(e))
            return {
                "user_id": sub,
                "role": mapped_role,
                "type": "access",
                "source": "platform_proxy",
                "platform_uid": sub,
                "platform_role": platform_role,
            }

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

        if token_part != (csrf_header.split(".")[0] if "." in csrf_header else csrf_header):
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
