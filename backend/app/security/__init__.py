"""
安全模块

本模块提供系统的安全防护能力，包括认证授权、注入防护、XSS防护等。

组件清单：
- JWTManager: JWT令牌管理（生成、验证、刷新）
- login_required: 登录验证装饰器
- admin_required: 管理员权限装饰器
- super_admin_required: 超级管理员权限装饰器
- csrf_protected: CSRF防护装饰器
- XSSProtector: XSS防护器
- PromptInjectionDetector: 提示词注入检测器
- CSRFProtector: CSRF防护器
"""

from app.security.auth import JWTManager, login_required, admin_required, super_admin_required, csrf_protected
from app.security.xss_protection import XSSProtector
from app.security.prompt_injection import PromptInjectionDetector
from app.security.csrf import CSRFProtector

__all__ = [
    "JWTManager",
    "login_required",
    "admin_required",
    "super_admin_required",
    "csrf_protected",
    "XSSProtector",
    "PromptInjectionDetector",
    "CSRFProtector",
]
