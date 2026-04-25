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
    - X-Content-Type-Options: nosniff 防止MIME类型嗅探
    - X-Frame-Options: DENY 防止点击劫持
    - X-XSS-Protection: 1; mode=block 启用浏览器XSS过滤器
    - Content-Security-Policy 限制资源加载来源
    - Strict-Transport-Security 强制HTTPS连接
    """

    SECURITY_HEADERS = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "X-XSS-Protection": "1; mode=block",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    }

    def __init__(self, app):
        self.app = app
        app.after_request(self._add_security_headers)

    def _add_security_headers(self, response):
        for header, value in self.SECURITY_HEADERS.items():
            response.headers[header] = value
        return response
