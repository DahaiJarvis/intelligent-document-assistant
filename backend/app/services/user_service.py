"""
用户服务模块

本模块处理用户注册、登录、权限管理等业务逻辑。

核心职责：
1. 用户注册：验证用户名/邮箱唯一性、密码强度、bcrypt加密
2. 用户登录：密码验证、失败次数限制、账户锁定、JWT Token生成
3. Token管理：Access Token和Refresh Token的生成与刷新
4. 用户管理：查询用户信息、修改密码、管理员创建用户

安全设计：
- 密码使用bcrypt加密存储，不存储明文
- 登录失败次数限制，超过阈值锁定账户
- JWT Token认证，Access Token短有效期
- XSS防护：用户输入清洗
"""

import bcrypt
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from flask import current_app
from sqlalchemy import desc

from app.extensions import db
from app.models.user import User
from app.models.chat import TokenUsage
from app.security.auth import JWTManager
from app.security.xss_protection import XSSProtector
from app.utils.logger import logger


class UserService:
    """
    用户服务 - 处理用户注册、登录、权限管理等业务逻辑

    安全设计：
    1. 密码使用bcrypt加密存储，不存储明文
    2. 登录失败次数限制，超过阈值锁定账户
    3. JWT Token认证，Access Token短有效期
    4. XSS防护：用户输入清洗
    """

    PASSWORD_MIN_LENGTH = 8
    PASSWORD_PATTERNS = [
        (r"[a-z]", "小写字母"),
        (r"[A-Z]", "大写字母"),
        (r"\d", "数字"),
    ]

    def register(self, username: str, email: str, password: str, role: str = "user") -> Dict[str, Any]:
        """
        用户注册

        处理流程：
        1. 验证用户名和邮箱唯一性
        2. 验证密码强度
        3. bcrypt加密密码
        4. 创建用户记录

        Args:
            username: 用户名
            email: 邮箱
            password: 明文密码
            role: 角色（admin/user）

        Returns:
            注册结果，包含用户信息和Token
        """
        if User.query.filter_by(username=username).first():
            return {"code": 400, "message": "用户名已存在"}

        if email and User.query.filter_by(email=email).first():
            return {"code": 400, "message": "邮箱已被注册"}

        password_validation = self._validate_password(password)
        if not password_validation["valid"]:
            return {"code": 400, "message": password_validation["message"]}

        username = XSSProtector.sanitize(username)
        email = XSSProtector.sanitize(email) if email else None

        password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

        user = User(
            username=username,
            email=email,
            password_hash=password_hash,
            role=role,
        )
        db.session.add(user)
        db.session.commit()

        tokens = JWTManager.generate_token_pair(user.id, user.role)

        logger.info("User registered: %s", username)
        return {
            "code": 200,
            "message": "注册成功",
            "data": {
                "user": user.to_dict(),
                **tokens,
            },
        }

    def login(self, username: str, password: str) -> Dict[str, Any]:
        """
        用户登录

        安全措施：
        1. 账户锁定：连续失败5次后锁定15分钟
        2. 密码验证：使用bcrypt.checkpw安全比对
        3. Token生成：生成Access Token和Refresh Token

        Args:
            username: 用户名
            password: 明文密码

        Returns:
            登录结果，包含用户信息和Token
        """
        user = User.query.filter_by(username=username).first()
        if user is None:
            return {"code": 401, "message": "用户名或密码错误"}

        if user.is_locked:
            return {"code": 403, "message": "账户已被锁定，请稍后重试"}

        if not bcrypt.checkpw(password.encode("utf-8"), user.password_hash.encode("utf-8")):
            user.login_attempts += 1
            max_attempts = current_app.config.get("MAX_LOGIN_ATTEMPTS", 5)
            if user.login_attempts >= max_attempts:
                lockout_duration = current_app.config.get("LOGIN_LOCKOUT_DURATION", 900)
                user.locked_until = datetime.now(timezone.utc) + timedelta(seconds=lockout_duration)
                logger.warning("Account locked: %s", username)
            db.session.commit()
            return {"code": 401, "message": "用户名或密码错误"}

        user.login_attempts = 0
        user.locked_until = None
        db.session.commit()

        tokens = JWTManager.generate_token_pair(user.id, user.role)

        logger.info("User logged in: %s", username)
        return {
            "code": 200,
            "message": "登录成功",
            "data": {
                "user": user.to_dict(),
                **tokens,
            },
        }

    def refresh_token(self, refresh_token: str) -> Dict[str, Any]:
        payload = JWTManager.verify_token(refresh_token, token_type="refresh")
        if payload is None:
            return {"code": 401, "message": "Refresh Token无效或已过期"}

        user = User.query.get(payload["user_id"])
        if user is None or not user.is_active:
            return {"code": 401, "message": "用户不存在或已禁用"}

        access_token = JWTManager.generate_access_token(user.id, user.role)
        return {
            "code": 200,
            "data": {"access_token": access_token},
        }

    def get_user(self, user_id: str) -> Optional[Dict]:
        user = User.query.get(user_id)
        return user.to_dict() if user else None

    @staticmethod
    def get_or_create_by_platform_uid(platform_uid: str, mapped_role: str = "user") -> User:
        """根据平台用户标识获取或自动创建IDA用户

        统一身份源改造核心方法：
        1. 通过platform_uid查找已关联的IDA用户
        2. 找到则直接返回该用户（使用IDA内部UUID）
        3. 未找到则自动创建新用户并关联platform_uid
        4. 返回的User对象包含IDA内部UUID，确保与知识库owner_id匹配

        自动创建的用户特征：
        - username: platform_{platform_uid}，标识来源
        - password_hash: 随机生成，平台用户不通过密码登录
        - platform_uid: 主平台的sub值
        - role: 从PLATFORM_ROLE_MAPPING映射后的角色

        Args:
            platform_uid: 主平台Token中的sub值（如"admin001"）
            mapped_role: 从平台角色映射后的本地角色

        Returns:
            User对象，包含IDA内部UUID
        """
        user = User.query.filter_by(platform_uid=platform_uid).first()
        if user:
            return user

        username = f"platform_{platform_uid}"
        existing_by_name = User.query.filter_by(username=username).first()
        if existing_by_name:
            existing_by_name.platform_uid = platform_uid
            if existing_by_name.role != mapped_role:
                existing_by_name.role = mapped_role
            db.session.commit()
            logger.info("关联平台用户: username=%s, platform_uid=%s", username, platform_uid)
            return existing_by_name

        random_password = secrets.token_hex(32)
        password_hash = bcrypt.hashpw(random_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

        user = User(
            username=username,
            email=f"{username}@platform.local",
            password_hash=password_hash,
            role=mapped_role,
            platform_uid=platform_uid,
            is_active=True,
        )
        try:
            db.session.add(user)
            db.session.commit()
        except Exception:
            db.session.rollback()
            user = User.query.filter_by(platform_uid=platform_uid).first()
            if user:
                return user
            raise
        logger.info("自动创建平台关联用户: username=%s, platform_uid=%s, role=%s", username, platform_uid, mapped_role)
        return user

    def list_users(self, page: int = 1, per_page: int = 20) -> Dict:
        pagination = User.query.order_by(desc(User.created_at)).paginate(
            page=page, per_page=per_page, error_out=False
        )
        return {
            "users": [u.to_dict() for u in pagination.items],
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
        }

    def update_user(self, user_id: str, **kwargs) -> Optional[Dict]:
        user = User.query.get(user_id)
        if user is None:
            return None

        if "email" in kwargs:
            user.email = XSSProtector.sanitize(kwargs["email"])
        if "role" in kwargs:
            user.role = kwargs["role"]
        if "is_active" in kwargs:
            user.is_active = kwargs["is_active"]

        db.session.commit()
        return user.to_dict()

    def change_password(self, user_id: str, old_password: str, new_password: str) -> Dict[str, Any]:
        user = User.query.get(user_id)
        if user is None:
            return {"code": 404, "message": "用户不存在"}

        if not bcrypt.checkpw(old_password.encode("utf-8"), user.password_hash.encode("utf-8")):
            return {"code": 401, "message": "原密码错误"}

        validation = self._validate_password(new_password)
        if not validation["valid"]:
            return {"code": 400, "message": validation["message"]}

        user.password_hash = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        db.session.commit()
        return {"code": 200, "message": "密码修改成功"}

    def create_user_by_admin(self, username: str, email: str, password: str, role: str = "user") -> Dict[str, Any]:
        """
        管理员创建用户

        仅超级管理员可调用，直接指定用户名、邮箱、密码和角色。

        Args:
            username: 用户名
            email: 邮箱
            password: 明文密码
            role: 角色（admin/user）

        Returns:
            创建结果，包含用户信息
        """
        if User.query.filter_by(username=username).first():
            return {"code": 400, "message": "用户名已存在"}

        if email and User.query.filter_by(email=email).first():
            return {"code": 400, "message": "邮箱已被注册"}

        password_validation = self._validate_password(password)
        if not password_validation["valid"]:
            return {"code": 400, "message": password_validation["message"]}

        if role not in ("admin", "user"):
            return {"code": 400, "message": "角色只能为 admin 或 user"}

        username = XSSProtector.sanitize(username)
        email = XSSProtector.sanitize(email) if email else None

        password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

        user = User(
            username=username,
            email=email,
            password_hash=password_hash,
            role=role,
        )
        db.session.add(user)
        db.session.commit()

        logger.info("Admin created user: %s (role: %s)", username, role)
        return {
            "code": 200,
            "message": "用户创建成功",
            "data": user.to_dict(),
        }

    def reset_password_by_admin(self, user_id: str, new_password: str) -> Dict[str, Any]:
        """
        管理员重置用户密码

        仅超级管理员可调用，无需提供原密码。

        Args:
            user_id: 目标用户ID
            new_password: 新密码明文

        Returns:
            操作结果
        """
        user = User.query.get(user_id)
        if user is None:
            return {"code": 404, "message": "用户不存在"}

        if user.role == "super_admin":
            return {"code": 403, "message": "不能重置超级管理员密码"}

        validation = self._validate_password(new_password)
        if not validation["valid"]:
            return {"code": 400, "message": validation["message"]}

        user.password_hash = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        user.login_attempts = 0
        user.locked_until = None
        db.session.commit()

        logger.info("Admin reset password for user: %s", user.username)
        return {"code": 200, "message": "密码重置成功"}

    def toggle_user_active(self, user_id: str) -> Dict[str, Any]:
        """
        管理员切换用户启用/禁用状态

        Args:
            user_id: 目标用户ID

        Returns:
            操作结果
        """
        user = User.query.get(user_id)
        if user is None:
            return {"code": 404, "message": "用户不存在"}

        if user.role == "super_admin":
            return {"code": 403, "message": "不能禁用超级管理员"}

        user.is_active = not user.is_active
        db.session.commit()

        status_text = "启用" if user.is_active else "禁用"
        logger.info("Admin %s user: %s", status_text, user.username)
        return {"code": 200, "message": f"用户已{status_text}", "data": user.to_dict()}

    def get_token_usage(self, user_id: str, days: int = 30) -> Dict[str, Any]:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        usages = TokenUsage.query.filter(
            TokenUsage.user_id == user_id,
            TokenUsage.created_at >= since,
        ).all()

        total_tokens = sum(u.total_tokens for u in usages)
        total_requests = len(usages)

        return {
            "total_tokens": total_tokens,
            "total_requests": total_requests,
            "period_days": days,
            "daily_usage": self._aggregate_daily(usages),
        }

    @staticmethod
    def _validate_password(password: str) -> Dict[str, Any]:
        if len(password) < UserService.PASSWORD_MIN_LENGTH:
            return {"valid": False, "message": f"密码长度不能少于{UserService.PASSWORD_MIN_LENGTH}位"}

        import re
        matched = sum(1 for pattern, _ in UserService.PASSWORD_PATTERNS if re.search(pattern, password))
        if matched < 2:
            return {"valid": False, "message": "密码必须包含大小写字母和数字中的至少两种"}

        return {"valid": True}

    @staticmethod
    def _aggregate_daily(usages) -> list:
        daily = {}
        for u in usages:
            date_str = u.created_at.strftime("%Y-%m-%d") if u.created_at else "unknown"
            if date_str not in daily:
                daily[date_str] = {"tokens": 0, "requests": 0}
            daily[date_str]["tokens"] += u.total_tokens
            daily[date_str]["requests"] += 1
        return [{"date": k, **v} for k, v in sorted(daily.items())]
