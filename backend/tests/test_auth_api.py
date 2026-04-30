import pytest
from app import create_app
from app.extensions import db as _db
from app.models.user import User


class TestAuthAPI:
    """认证API测试 - 验证登录、注册、令牌刷新及HttpOnly Cookie认证流程"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.app = create_app("testing")
        self.app.config["TESTING"] = True
        with self.app.app_context():
            _db.create_all()
            self._ensure_super_admin()
            yield
            _db.session.remove()
            _db.drop_all()

    @staticmethod
    def _ensure_super_admin():
        import bcrypt
        admin = User.query.filter_by(role="super_admin").first()
        if admin is None:
            password_hash = bcrypt.hashpw("admin123".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
            admin = User(
                username="admin",
                email="admin@system.local",
                password_hash=password_hash,
                role="super_admin",
                is_active=True,
            )
            _db.session.add(admin)
            _db.session.commit()

    def _login(self, client, username="admin", password="admin123"):
        return client.post("/api/v1/auth/login", json={
            "username": username,
            "password": password,
        })

    @staticmethod
    def _get_cookie_value(client, name):
        for key, cookie in client._cookies.items():
            if cookie.key == name:
                return cookie.value
        return None

    @staticmethod
    def _has_cookie(client, name):
        for key, cookie in client._cookies.items():
            if cookie.key == name:
                return True
        return False

    def test_login_success(self):
        client = self.app.test_client()
        resp = self._login(client)
        data = resp.get_json()
        assert resp.status_code == 200
        assert data["code"] == 200
        assert "user" in data["data"]
        assert "csrf_token" in data["data"]
        assert "access_token" not in data["data"]
        assert "refresh_token" not in data["data"]
        assert self._has_cookie(client, "access_token")
        assert self._has_cookie(client, "refresh_token")
        assert self._has_cookie(client, "csrf_token")

    def test_login_wrong_password(self):
        client = self.app.test_client()
        resp = client.post("/api/v1/auth/login", json={
            "username": "admin",
            "password": "wrongpassword",
        })
        data = resp.get_json()
        assert data["code"] == 401

    def test_login_missing_fields(self):
        client = self.app.test_client()
        resp = client.post("/api/v1/auth/login", json={})
        data = resp.get_json()
        assert data["code"] == 400

    def test_login_nonexistent_user(self):
        client = self.app.test_client()
        resp = client.post("/api/v1/auth/login", json={
            "username": "nonexistent",
            "password": "password123",
        })
        data = resp.get_json()
        assert data["code"] == 401

    def test_refresh_token_via_cookie(self):
        client = self.app.test_client()
        self._login(client)
        assert self._has_cookie(client, "refresh_token")
        resp = client.post("/api/v1/auth/refresh")
        data = resp.get_json()
        assert data["code"] == 200

    def test_refresh_token_invalid(self):
        client = self.app.test_client()
        client.set_cookie("refresh_token", "invalid_token", path="/api/v1/auth/refresh")
        resp = client.post("/api/v1/auth/refresh")
        data = resp.get_json()
        assert data["code"] == 401

    def test_get_current_user_via_cookie(self):
        client = self.app.test_client()
        self._login(client)
        resp = client.get("/api/v1/auth/me")
        data = resp.get_json()
        assert data["code"] == 200
        assert "data" in data

    def test_get_current_user_unauthenticated(self):
        client = self.app.test_client()
        resp = client.get("/api/v1/auth/me")
        data = resp.get_json()
        assert data["code"] == 401

    def test_register_requires_super_admin(self):
        client = self.app.test_client()
        resp = client.post("/api/v1/auth/register", json={
            "username": "newuser",
            "password": "NewUser1234",
        })
        assert resp.get_json()["code"] in (401, 403)

    def test_register_by_super_admin(self):
        client = self.app.test_client()
        self._login(client)
        csrf_cookie = self._get_cookie_value(client, "csrf_token") or ""
        csrf_token = csrf_cookie.split(".")[0] if csrf_cookie else ""
        headers = {}
        if csrf_token:
            headers["X-CSRF-Token"] = csrf_token
        resp = client.post("/api/v1/auth/register", json={
            "username": "newuser",
            "password": "NewUser1234",
            "email": "newuser@test.com",
            "role": "user",
        }, headers=headers)
        data = resp.get_json()
        assert data["code"] == 200

    def test_logout_clears_cookies(self):
        client = self.app.test_client()
        self._login(client)
        assert self._has_cookie(client, "access_token")
        resp = client.post("/api/v1/auth/logout")
        assert resp.status_code == 200
        set_cookie_headers = resp.headers.getlist("Set-Cookie")
        cleared_names = set()
        for header in set_cookie_headers:
            for name in ("access_token", "refresh_token", "csrf_token"):
                if name in header and "Max-Age=0" in header:
                    cleared_names.add(name)
        assert "access_token" in cleared_names
        assert "refresh_token" in cleared_names
        assert "csrf_token" in cleared_names
