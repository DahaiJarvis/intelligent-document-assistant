import pytest
from app import create_app
from app.security.auth import JWTManager


class TestJWTManager:
    """JWT令牌管理器测试 - 验证令牌生成、验证和用户提取功能"""

    @pytest.fixture(autouse=True)
    def setup_app(self):
        self.app = create_app("testing")
        with self.app.app_context():
            yield

    def test_generate_access_token(self):
        token = JWTManager.generate_access_token("user_001", "user")
        assert isinstance(token, str)
        assert len(token) > 0

    def test_generate_refresh_token(self):
        token = JWTManager.generate_refresh_token("user_001")
        assert isinstance(token, str)
        assert len(token) > 0

    def test_generate_token_pair(self):
        pair = JWTManager.generate_token_pair("user_001", "admin")
        assert "access_token" in pair
        assert "refresh_token" in pair
        assert pair["access_token"] != pair["refresh_token"]

    def test_verify_access_token(self):
        token = JWTManager.generate_access_token("user_002", "user")
        payload = JWTManager.verify_token(token, token_type="access")
        assert payload is not None
        assert payload["user_id"] == "user_002"
        assert payload["role"] == "user"
        assert payload["type"] == "access"

    def test_verify_refresh_token(self):
        token = JWTManager.generate_refresh_token("user_003")
        payload = JWTManager.verify_token(token, token_type="refresh")
        assert payload is not None
        assert payload["user_id"] == "user_003"
        assert payload["type"] == "refresh"

    def test_verify_token_type_mismatch(self):
        access_token = JWTManager.generate_access_token("user_004", "user")
        payload = JWTManager.verify_token(access_token, token_type="refresh")
        assert payload is None

    def test_verify_invalid_token(self):
        payload = JWTManager.verify_token("invalid.token.string", token_type="access")
        assert payload is None

    def test_verify_empty_token(self):
        payload = JWTManager.verify_token("", token_type="access")
        assert payload is None

    def test_access_token_contains_required_fields(self):
        token = JWTManager.generate_access_token("user_005", "admin")
        payload = JWTManager.verify_token(token, token_type="access")
        assert "user_id" in payload
        assert "role" in payload
        assert "type" in payload
        assert "exp" in payload
        assert "iat" in payload

    def test_refresh_token_no_role_field(self):
        token = JWTManager.generate_refresh_token("user_006")
        payload = JWTManager.verify_token(token, token_type="refresh")
        assert "role" not in payload
        assert "user_id" in payload
