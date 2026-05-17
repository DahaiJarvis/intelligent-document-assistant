"""
CSRF防护模块

本模块实现跨站请求伪造(CSRF)防护，采用双重提交Cookie模式。

防护策略：
1. 双重提交Cookie模式：生成CSRF Token存入Cookie，
   前端在请求头中携带同一Token，后端验证两者匹配
2. SameSite Cookie属性：限制跨站Cookie发送
3. Origin/Referer校验：验证请求来源合法性

工作流程：
1. 登录时生成CSRF Token，存入非HttpOnly Cookie（前端可读）
2. 前端从Cookie读取Token，放入请求头X-CSRF-Token
3. 后端验证请求头中的Token与Cookie中的Token签名是否匹配
"""

import hashlib
import hmac
import secrets
from typing import Optional

from flask import current_app, request

from app.utils.logger import logger


class CSRFProtector:
    """
    CSRF防护器 - 防止跨站请求伪造攻击

    防护策略：
    1. 双重提交Cookie模式：生成CSRF Token存入Cookie，
       前端在请求头中携带同一Token，后端验证两者匹配
    2. SameSite Cookie属性：限制跨站Cookie发送
    3. Origin/Referer校验：验证请求来源合法性
    """

    @staticmethod
    def generate_token() -> str:
        return secrets.token_hex(32)

    @staticmethod
    def generate_token_signature(token: str) -> str:
        secret = current_app.config.get("SECRET_KEY", "default-secret")
        return hmac.new(
            secret.encode("utf-8"), token.encode("utf-8"), hashlib.sha256
        ).hexdigest()

    @staticmethod
    def validate_token(token: str, signature: str) -> bool:
        expected = CSRFProtector.generate_token_signature(token)
        return hmac.compare_digest(expected, signature)

    @staticmethod
    def validate_origin() -> bool:
        origin = request.headers.get("Origin", "")
        referer = request.headers.get("Referer", "")

        if not origin and not referer:
            if request.method in ("POST", "PUT", "PATCH", "DELETE"):
                logger.warning(
                    "CSRF Origin check failed: no Origin/Referer for %s %s",
                    request.method, request.path,
                )
                return False
            return True

        allowed_origins = current_app.config.get("CORS_ORIGINS", "").split(",")
        if origin:
            return origin in allowed_origins
        if referer:
            for allowed in allowed_origins:
                if referer.startswith(allowed):
                    return True
        return False
