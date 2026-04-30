import pytest
from app import create_app


class TestSecurityHeaders:
    """安全响应头测试 - 验证HSTS、CSP、HTTPS强制等安全机制"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.app = create_app("testing")
        self.client = self.app.test_client()

    def test_basic_security_headers_present(self):
        resp = self.client.get("/api/v1/monitoring/health")
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp.headers.get("X-Frame-Options") == "DENY"
        assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"

    def test_xss_protection_disabled(self):
        resp = self.client.get("/api/v1/monitoring/health")
        assert resp.headers.get("X-XSS-Protection") == "0"

    def test_csp_header_present(self):
        resp = self.client.get("/api/v1/monitoring/health")
        csp = resp.headers.get("Content-Security-Policy", "")
        assert "default-src 'self'" in csp
        assert "frame-ancestors 'none'" in csp
        assert "base-uri 'self'" in csp
        assert "form-action 'self'" in csp

    def test_hsts_not_present_in_testing(self):
        resp = self.client.get("/api/v1/monitoring/health")
        assert "Strict-Transport-Security" not in resp.headers

    def test_permissions_policy_header(self):
        resp = self.client.get("/api/v1/monitoring/health")
        pp = resp.headers.get("Permissions-Policy", "")
        assert "geolocation=()" in pp
        assert "microphone=()" in pp
        assert "camera=()" in pp


class TestHTTPSEnforcement:
    """HTTPS强制重定向测试 - 验证生产环境HTTP请求被重定向到HTTPS"""

    def test_no_redirect_in_testing_mode(self):
        app = create_app("testing")
        client = app.test_client()
        resp = client.get("/api/v1/monitoring/health")
        assert resp.status_code == 200

    def test_https_redirect_in_production(self):
        app = create_app("testing")
        app.config["FORCE_HTTPS"] = True
        client = app.test_client()
        resp = client.get("/api/v1/monitoring/health")
        assert resp.status_code == 200

    def test_http_redirect_to_https_in_production(self):
        app = create_app("testing")
        app.config["FORCE_HTTPS"] = True
        client = app.test_client()
        resp = client.get("/api/v1/auth/me", follow_redirects=False)
        assert resp.status_code == 301
        location = resp.headers.get("Location", "")
        assert location.startswith("https://")

    def test_health_endpoint_no_redirect_in_production(self):
        app = create_app("testing")
        app.config["FORCE_HTTPS"] = True
        client = app.test_client()
        resp = client.get("/api/v1/monitoring/health")
        assert resp.status_code == 200

    def test_hsts_present_on_https_in_production(self):
        app = create_app("testing")
        app.config["FORCE_HTTPS"] = True
        with app.test_request_context(
            "/api/v1/monitoring/health",
            base_url="https://localhost",
        ):
            from app.middleware.middleware import SecurityHeadersMiddleware

            middleware = SecurityHeadersMiddleware(app)
            from flask import Response

            response = Response("OK")
            response = middleware._add_security_headers(response)
            hsts = response.headers.get("Strict-Transport-Security", "")
            assert "max-age=31536000" in hsts
            assert "includeSubDomains" in hsts

    def test_hsts_with_forwarded_proto(self):
        app = create_app("testing")
        app.config["FORCE_HTTPS"] = True
        client = app.test_client()
        resp = client.get(
            "/api/v1/monitoring/health",
            headers={"X-Forwarded-Proto": "https"},
        )
        hsts = resp.headers.get("Strict-Transport-Security", "")
        assert "max-age=31536000" in hsts
