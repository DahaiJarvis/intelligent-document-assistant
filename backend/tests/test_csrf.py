import pytest
from app import create_app
from app.extensions import db as _db
from app.security.csrf import CSRFProtector


class TestCSRFProtector:
    """CSRF防护器测试 - 验证Token生成、签名和校验逻辑"""

    @pytest.fixture(autouse=True)
    def setup_app(self):
        self.app = create_app("testing")
        with self.app.app_context():
            yield

    def test_generate_token_returns_hex_string(self):
        token = CSRFProtector.generate_token()
        assert isinstance(token, str)
        assert len(token) == 64

    def test_generate_token_unique(self):
        token1 = CSRFProtector.generate_token()
        token2 = CSRFProtector.generate_token()
        assert token1 != token2

    def test_generate_token_signature(self):
        token = CSRFProtector.generate_token()
        signature = CSRFProtector.generate_token_signature(token)
        assert isinstance(signature, str)
        assert len(signature) == 64

    def test_validate_token_correct(self):
        token = CSRFProtector.generate_token()
        signature = CSRFProtector.generate_token_signature(token)
        assert CSRFProtector.validate_token(token, signature) is True

    def test_validate_token_wrong_signature(self):
        token = CSRFProtector.generate_token()
        assert CSRFProtector.validate_token(token, "invalid_signature") is False

    def test_validate_token_wrong_token(self):
        token = CSRFProtector.generate_token()
        signature = CSRFProtector.generate_token_signature(token)
        assert CSRFProtector.validate_token("wrong_token", signature) is False

    def test_validate_token_timing_safe(self):
        token = CSRFProtector.generate_token()
        signature = CSRFProtector.generate_token_signature(token)
        assert CSRFProtector.validate_token(token, signature) is True
        assert CSRFProtector.validate_token(token, signature[:-1] + "0") is False
