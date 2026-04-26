import time
from flask import request, g
from app.utils.logger import logger

AUDIT_ACTIONS = {
    "POST": {
        "/api/auth/login": ("login", "auth"),
        "/api/auth/register": ("register", "user"),
        "/api/auth/refresh": ("token_refresh", "auth"),
        "/api/knowledge-bases": ("create", "knowledge_base"),
        "/api/qa/ask": ("ask", "qa"),
        "/api/qa/ask/stream": ("ask_stream", "qa"),
        "/api/qa/sessions": ("create", "session"),
        "/api/admin/departments": ("create", "department"),
        "/api/admin/departments": ("add_member", "department"),
    },
    "PUT": {
        "/api/knowledge-bases": ("update", "knowledge_base"),
        "/api/users": ("update", "user"),
        "/api/admin/departments": ("update", "department"),
        "/api/admin/knowledge-bases": ("admin_update", "knowledge_base"),
    },
    "DELETE": {
        "/api/knowledge-bases": ("delete", "knowledge_base"),
        "/api/qa/sessions": ("delete", "session"),
        "/api/admin/departments": ("delete", "department"),
        "/api/admin/knowledge-bases": ("admin_delete", "knowledge_base"),
    },
}


class RequestLoggingMiddleware:
    """
    请求日志中间件 - 记录每个HTTP请求的详细信息

    记录内容：请求方法、路径、状态码、响应时间、用户ID
    用于性能监控和问题排查。
    """

    def __init__(self, app):
        self.app = app
        app.before_request(self._before_request)
        app.after_request(self._after_request)

    def _before_request(self):
        g.start_time = time.time()
        g.request_id = request.headers.get("X-Request-ID", "")

    def _after_request(self, response):
        if hasattr(g, "start_time"):
            duration = time.time() - g.start_time
            user_id = getattr(request, "current_user", {}).get("user_id", "anonymous")
            logger.info(
                "%s %s %s %s %.3fs user=%s",
                request.method,
                request.path,
                response.status_code,
                g.request_id,
                duration,
                user_id,
            )

            self._record_audit(response)

        return response

    @staticmethod
    def _record_audit(response):
        """
        自动记录审计日志 - 对关键API操作进行审计

        仅记录写操作（POST/PUT/DELETE），跳过GET请求
        """
        method = request.method
        path = request.path

        if method not in AUDIT_ACTIONS:
            return

        matched_action = None
        matched_resource = None
        for route_path, (action, resource) in AUDIT_ACTIONS[method].items():
            if path.startswith(route_path):
                matched_action = action
                matched_resource = resource
                break

        if not matched_action:
            return

        try:
            from app.services.audit_service import AuditService

            user = getattr(request, "current_user", {})
            status = "success" if 200 <= response.status_code < 400 else "failed"

            resource_id = None
            parts = path.rstrip("/").split("/")
            if len(parts) > 0:
                last_part = parts[-1]
                if len(last_part) == 36 and "-" in last_part:
                    resource_id = last_part

            AuditService.log(
                action=matched_action,
                resource_type=matched_resource,
                user_id=user.get("user_id"),
                username=user.get("username"),
                resource_id=resource_id,
                ip_address=request.remote_addr,
                user_agent=request.headers.get("User-Agent", ""),
                status=status,
            )
        except Exception as e:
            logger.warning("Failed to record audit: %s", str(e))


class ExceptionHandlerMiddleware:
    """
    全局异常处理中间件 - 捕获未处理的异常并返回统一格式的错误响应

    确保所有异常都返回JSON格式响应，避免暴露内部堆栈信息。
    生产环境下隐藏异常详情，开发环境下显示用于调试。
    """

    def __init__(self, app):
        self.app = app
        app.register_error_handler(400, self._handle_bad_request)
        app.register_error_handler(404, self._handle_not_found)
        app.register_error_handler(500, self._handle_internal_error)

    @staticmethod
    def _handle_bad_request(e):
        from flask import jsonify
        return jsonify({"code": 400, "message": str(e)}), 400

    @staticmethod
    def _handle_not_found(e):
        from flask import jsonify
        return jsonify({"code": 404, "message": "请求的资源不存在"}), 404

    @staticmethod
    def _handle_internal_error(e):
        from flask import jsonify
        logger.error("Internal server error: %s", str(e), exc_info=True)
        return jsonify({"code": 500, "message": "服务器内部错误"}), 500


class SecurityHeadersMiddleware:
    """
    安全响应头中间件 - 为每个HTTP响应添加安全相关的响应头

    安全头说明：
    - Strict-Transport-Security: 强制浏览器使用HTTPS连接（HSTS）
    - X-Content-Type-Options: nosniff 防止MIME类型嗅探
    - X-Frame-Options: DENY 防止点击劫持
    - X-XSS-Protection: 0 禁用旧版XSS过滤器（现代浏览器已弃用，避免误报）
    - Content-Security-Policy: 限制资源加载来源，防止XSS和数据泄露
    - Referrer-Policy: 控制Referer头泄露
    - Permissions-Policy: 禁用不需要的浏览器API
    """

    SECURITY_HEADERS = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "X-XSS-Protection": "0",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    }

    CSP_POLICY = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: blob:; "
        "connect-src 'self' https://dashscope.aliyuncs.com; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )

    HSTS_MAX_AGE = 31536000
    HSTS_INCLUDE_SUBDOMAINS = True
    HSTS_PRELOAD = False

    def __init__(self, app):
        self.app = app
        app.before_request(self._enforce_https)
        app.after_request(self._add_security_headers)

    def _enforce_https(self):
        """
        HTTPS强制重定向 - 生产环境下将HTTP请求重定向到HTTPS

        检测逻辑：
        1. 优先检查X-Forwarded-Proto头（反向代理场景）
        2. 回退检查request.is_secure（直连场景）

        仅在生产环境生效，开发和测试环境跳过。
        健康检查端点（/api/monitoring/health）跳过重定向，
        避免负载均衡器健康检查失败。
        """
        if not self.app.config.get("FORCE_HTTPS", False):
            return None

        if request.path.startswith("/api/monitoring/health"):
            return None

        forwarded_proto = request.headers.get("X-Forwarded-Proto", "").lower()
        is_secure = forwarded_proto == "https" or request.is_secure

        if not is_secure:
            from flask import redirect, url_for

            https_url = request.url.replace("http://", "https://", 1)
            return redirect(https_url, code=301)

        return None

    def _add_security_headers(self, response):
        for header, value in self.SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)

        response.headers.setdefault("Content-Security-Policy", self.CSP_POLICY)

        if self._should_add_hsts():
            hsts_value = f"max-age={self.HSTS_MAX_AGE}"
            if self.HSTS_INCLUDE_SUBDOMAINS:
                hsts_value += "; includeSubDomains"
            if self.HSTS_PRELOAD:
                hsts_value += "; preload"
            response.headers.setdefault("Strict-Transport-Security", hsts_value)

        return response

    def _should_add_hsts(self):
        """
        判断是否添加HSTS头

        HSTS仅在以下条件同时满足时启用：
        1. 生产环境或FORCE_HTTPS配置为True
        2. 当前请求通过HTTPS到达

        注意：在HTTP响应中添加HSTS头无意义且违反规范，
        浏览器会忽略非HTTPS响应中的HSTS头。
        """
        force_https = self.app.config.get("FORCE_HTTPS", False)
        if not force_https:
            return False

        forwarded_proto = request.headers.get("X-Forwarded-Proto", "").lower()
        return forwarded_proto == "https" or request.is_secure
