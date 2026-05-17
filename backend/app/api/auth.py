"""
认证API模块

本模块提供用户认证相关的HTTP接口，包括注册、登录、Token刷新、登出等。

接口列表：
- POST /register: 注册新用户（需超级管理员权限）
- POST /login: 用户登录（限流5次/分钟）
- POST /refresh: 刷新Access Token
- POST /logout: 用户登出
- GET /me: 获取当前登录用户信息

安全机制：
1. JWT双Token认证：
   - Access Token: 短期令牌（默认1小时），用于API请求鉴权
   - Refresh Token: 长期令牌（默认7天），用于刷新Access Token

2. HttpOnly Cookie存储：
   - JWT令牌存储在HttpOnly Cookie中，防止XSS攻击窃取Token
   - Secure标志：生产环境仅通过HTTPS传输
   - SameSite=Lax：防止CSRF攻击

3. CSRF防护：
   - CSRF Token通过非HttpOnly Cookie下发，前端读取后放入请求头
   - CSRF Token签名验证确保Token未被篡改

4. 限流保护：
   - 登录接口限流5次/分钟，防止暴力破解
"""

from flask import Blueprint, request, jsonify, current_app

from app.services.user_service import UserService
from app.security.auth import JWTManager, super_admin_required
from app.security.csrf import CSRFProtector
from app.extensions import limiter

auth_bp = Blueprint("auth", __name__, url_prefix="/api/v1/auth")


def _set_token_cookies(response, access_token: str, refresh_token: str):
    """
    将JWT令牌设置为HttpOnly安全Cookie

    安全措施：
    1. HttpOnly: 阻止JavaScript访问Cookie，防止XSS窃取Token
    2. Secure: 仅通过HTTPS传输（生产环境强制启用）
    3. SameSite=Lax: 防止CSRF攻击，允许顶级导航携带Cookie
    4. Path=/api: 限制Cookie仅发送到API路径，减少攻击面
    """
    is_production = current_app.config.get("ENV") == "production" or not current_app.debug
    secure_flag = is_production
    samesite_value = "Lax"

    response.set_cookie(
        "access_token",
        access_token,
        httponly=True,
        secure=secure_flag,
        samesite=samesite_value,
        path="/api",
        max_age=current_app.config.get("JWT_ACCESS_TOKEN_EXPIRES", 3600),
    )
    response.set_cookie(
        "refresh_token",
        refresh_token,
        httponly=True,
        secure=secure_flag,
        samesite=samesite_value,
        path="/api/v1/auth/refresh",
        max_age=current_app.config.get("JWT_REFRESH_TOKEN_EXPIRES", 604800),
    )


def _clear_token_cookies(response):
    response.delete_cookie("access_token", path="/api")
    response.delete_cookie("refresh_token", path="/api/v1/auth/refresh")
    response.delete_cookie("csrf_token", path="/api")


@auth_bp.route("/register", methods=["POST"])
@super_admin_required
def register():
    """注册新用户
    ---
    tags:
      - 认证
    security:
      - BearerAuth: []
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - username
            - password
          properties:
            username:
              type: string
              description: 用户名
              example: newuser
            password:
              type: string
              description: 密码
              example: password123
            email:
              type: string
              description: 邮箱（可选）
              example: user@example.com
            role:
              type: string
              description: 角色，默认user
              enum: [user, admin, super_admin]
              example: user
    responses:
      200:
        description: 注册成功
        schema:
          type: object
          properties:
            code:
              type: integer
              example: 200
            message:
              type: string
              example: 用户创建成功
            data:
              type: object
      400:
        description: 参数错误
      403:
        description: 无权限（需要超级管理员）
    """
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
    """用户登录
    ---
    tags:
      - 认证
    parameters:
      - in: body
        name: body
        required: true
        schema:
          type: object
          required:
            - username
            - password
          properties:
            username:
              type: string
              description: 用户名
              example: admin
            password:
              type: string
              description: 密码
              example: admin123
    responses:
      200:
        description: 登录成功，JWT令牌通过HttpOnly Cookie下发
        schema:
          type: object
          properties:
            code:
              type: integer
              example: 200
            message:
              type: string
              example: 登录成功
            data:
              type: object
              properties:
                user:
                  type: object
                csrf_token:
                  type: string
      401:
        description: 用户名或密码错误
    """
    data = request.get_json()
    if not data or not data.get("username") or not data.get("password"):
        return jsonify({"code": 400, "message": "用户名和密码不能为空"}), 400

    user_service = UserService()
    result = user_service.login(
        username=data["username"],
        password=data["password"],
    )

    if result.get("code") != 200:
        return jsonify(result), result.get("code", 200)

    access_token = result["data"]["access_token"]
    refresh_token = result["data"]["refresh_token"]
    user_data = result["data"]["user"]

    csrf_token = CSRFProtector.generate_token()
    csrf_signature = CSRFProtector.generate_token_signature(csrf_token)

    is_production = current_app.config.get("ENV") == "production" or not current_app.debug
    secure_flag = is_production

    response = jsonify({
        "code": 200,
        "message": "登录成功",
        "data": {
            "user": user_data,
            "csrf_token": csrf_token,
        },
    })

    _set_token_cookies(response, access_token, refresh_token)

    response.set_cookie(
        "csrf_token",
        f"{csrf_token}.{csrf_signature}",
        httponly=False,
        secure=secure_flag,
        samesite="Lax",
        path="/api",
        max_age=current_app.config.get("JWT_ACCESS_TOKEN_EXPIRES", 3600),
    )

    return response


@auth_bp.route("/refresh", methods=["POST"])
def refresh():
    """刷新Access Token
    ---
    tags:
      - 认证
    parameters:
      - in: body
        name: body
        required: false
        schema:
          type: object
          properties:
            refresh_token:
              type: string
              description: Refresh Token（优先从Cookie读取，此字段为兼容旧版）
    responses:
      200:
        description: 刷新成功，新Access Token通过Cookie下发
        schema:
          type: object
          properties:
            code:
              type: integer
              example: 200
            data:
              type: object
              properties:
                access_token:
                  type: string
                csrf_token:
                  type: string
      400:
        description: Refresh Token不能为空
      401:
        description: Token无效或已过期
    """
    refresh_token = request.cookies.get("refresh_token")

    if not refresh_token:
        data = request.get_json(silent=True) or {}
        refresh_token = data.get("refresh_token")

    if not refresh_token:
        return jsonify({"code": 400, "message": "Refresh Token不能为空"}), 400

    user_service = UserService()
    result = user_service.refresh_token(refresh_token)

    if result.get("code") != 200:
        return jsonify(result), result.get("code", 200)

    new_access_token = result["data"]["access_token"]

    csrf_token = CSRFProtector.generate_token()
    csrf_signature = CSRFProtector.generate_token_signature(csrf_token)

    is_production = current_app.config.get("ENV") == "production" or not current_app.debug
    secure_flag = is_production

    response = jsonify({
        "code": 200,
        "data": {
            "access_token": new_access_token,
            "csrf_token": csrf_token,
        },
    })

    response.set_cookie(
        "access_token",
        new_access_token,
        httponly=True,
        secure=secure_flag,
        samesite="Lax",
        path="/api",
        max_age=current_app.config.get("JWT_ACCESS_TOKEN_EXPIRES", 3600),
    )

    response.set_cookie(
        "csrf_token",
        f"{csrf_token}.{csrf_signature}",
        httponly=False,
        secure=secure_flag,
        samesite="Lax",
        path="/api",
        max_age=current_app.config.get("JWT_ACCESS_TOKEN_EXPIRES", 3600),
    )

    return response


@auth_bp.route("/logout", methods=["POST"])
def logout():
    """用户登出
    ---
    tags:
      - 认证
    responses:
      200:
        description: 登出成功，清除所有Token Cookie
        schema:
          type: object
          properties:
            code:
              type: integer
              example: 200
            message:
              type: string
              example: 登出成功
    """
    response = jsonify({"code": 200, "message": "登出成功"})
    _clear_token_cookies(response)
    return response


@auth_bp.route("/me", methods=["GET"])
def get_current_user():
    """获取当前登录用户信息
    ---
    tags:
      - 认证
    security:
      - BearerAuth: []
      - CookieAuth: []
    responses:
      200:
        description: 成功获取用户信息
        schema:
          type: object
          properties:
            code:
              type: integer
              example: 200
            data:
              type: object
      401:
        description: 未登录或登录已过期
      404:
        description: 用户不存在
    """
    user = JWTManager.get_current_user()
    if user is None:
        return jsonify({"code": 401, "message": "未登录或登录已过期"}), 401

    user_service = UserService()
    user_data = user_service.get_user(user["user_id"])
    if user_data is None:
        return jsonify({"code": 404, "message": "用户不存在"}), 404
    return jsonify({"code": 200, "data": user_data})
