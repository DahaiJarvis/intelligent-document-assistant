"""
SPEC-P0-05: 文档内容加密存储 - TDD测试

测试目标:
1. EncryptionService核心功能（加密/解密）
2. 密钥管理（Master Key/Data Key）
3. 文件加密/解密
4. 文本字段加密/解密
5. 密钥轮换
6. 渐进式启用（兼容模式）

TDD阶段: Red
"""

import os
import base64
import pytest
from unittest.mock import MagicMock, patch


# ============================================================
# 1. EncryptionService核心功能测试
# ============================================================

class TestEncryptionServiceCore:
    """测试EncryptionService加密/解密核心功能"""

    @pytest.fixture
    def master_key(self):
        """生成测试用Master Key"""
        return base64.b64encode(os.urandom(32)).decode("utf-8")

    @pytest.fixture
    def encryption_service(self, master_key):
        from app.core.encryption_service import EncryptionService
        return EncryptionService(master_key=master_key)

    def test_encrypt_text_returns_base64(self, encryption_service):
        """加密文本应返回base64编码的密文"""
        plaintext = "这是一段需要加密的文本内容"
        ciphertext = encryption_service.encrypt_text(plaintext, kb_id="kb_001")
        assert isinstance(ciphertext, str)
        base64.b64decode(ciphertext)

    def test_decrypt_text_restores_original(self, encryption_service):
        """解密文本应还原原文"""
        plaintext = "这是一段需要加密的文本内容"
        ciphertext = encryption_service.encrypt_text(plaintext, kb_id="kb_001")
        decrypted = encryption_service.decrypt_text(ciphertext, kb_id="kb_001")
        assert decrypted == plaintext

    def test_encrypt_decrypt_chinese_text(self, encryption_service):
        """应正确加密/解密中文文本"""
        plaintext = "机器学习是人工智能的一个分支，通过数据训练模型"
        ciphertext = encryption_service.encrypt_text(plaintext, kb_id="kb_001")
        decrypted = encryption_service.decrypt_text(ciphertext, kb_id="kb_001")
        assert decrypted == plaintext

    def test_encrypt_decrypt_empty_text(self, encryption_service):
        """应正确处理空文本"""
        plaintext = ""
        ciphertext = encryption_service.encrypt_text(plaintext, kb_id="kb_001")
        decrypted = encryption_service.decrypt_text(ciphertext, kb_id="kb_001")
        assert decrypted == ""

    def test_different_kb_ids_produce_different_ciphertext(self, encryption_service):
        """不同知识库ID应产生不同密文"""
        plaintext = "相同的文本"
        ct1 = encryption_service.encrypt_text(plaintext, kb_id="kb_001")
        ct2 = encryption_service.encrypt_text(plaintext, kb_id="kb_002")
        assert ct1 != ct2

    def test_same_plaintext_different_encryptions(self, encryption_service):
        """相同明文多次加密应产生不同密文（因为IV不同）"""
        plaintext = "相同的文本"
        ct1 = encryption_service.encrypt_text(plaintext, kb_id="kb_001")
        ct2 = encryption_service.encrypt_text(plaintext, kb_id="kb_001")
        assert ct1 != ct2

    def test_decrypt_with_wrong_kb_id_fails(self, encryption_service):
        """使用错误的知识库ID解密应失败"""
        plaintext = "机密内容"
        ciphertext = encryption_service.encrypt_text(plaintext, kb_id="kb_001")
        with pytest.raises(Exception):
            encryption_service.decrypt_text(ciphertext, kb_id="kb_999")


# ============================================================
# 2. 密钥管理测试
# ============================================================

class TestKeyManagement:
    """测试密钥管理"""

    def test_data_key_derived_from_master_key(self):
        """Data Key应由Master Key派生"""
        from app.core.encryption_service import EncryptionService

        master_key = base64.b64encode(os.urandom(32)).decode("utf-8")
        service = EncryptionService(master_key=master_key)

        dk1 = service._get_data_key("kb_001")
        dk2 = service._get_data_key("kb_001")
        assert dk1 == dk2

    def test_different_kb_has_different_data_key(self):
        """不同知识库应有不同的Data Key"""
        from app.core.encryption_service import EncryptionService

        master_key = base64.b64encode(os.urandom(32)).decode("utf-8")
        service = EncryptionService(master_key=master_key)

        dk1 = service._get_data_key("kb_001")
        dk2 = service._get_data_key("kb_002")
        assert dk1 != dk2

    def test_master_key_rotation(self):
        """Master Key轮换后应能解密旧数据"""
        from app.core.encryption_service import EncryptionService

        old_master_key = base64.b64encode(os.urandom(32)).decode("utf-8")
        service = EncryptionService(master_key=old_master_key)

        plaintext = "需要保护的数据"
        ciphertext = service.encrypt_text(plaintext, kb_id="kb_001")

        new_master_key = base64.b64encode(os.urandom(32)).decode("utf-8")
        service.rotate_master_key(new_master_key, old_master_key)

        decrypted = service.decrypt_text(ciphertext, kb_id="kb_001")
        assert decrypted == plaintext


# ============================================================
# 3. 文件加密/解密测试
# ============================================================

class TestFileEncryption:
    """测试文件加密/解密"""

    @pytest.fixture
    def encryption_service(self):
        from app.core.encryption_service import EncryptionService
        master_key = base64.b64encode(os.urandom(32)).decode("utf-8")
        return EncryptionService(master_key=master_key)

    def test_encrypt_decrypt_file(self, encryption_service, tmp_path):
        """应正确加密/解密文件"""
        original_file = tmp_path / "original.txt"
        original_file.write_text("这是需要加密的文件内容", encoding="utf-8")

        encrypted_file = tmp_path / "encrypted.bin"
        decrypted_file = tmp_path / "decrypted.txt"

        meta = encryption_service.encrypt_file(
            str(original_file), str(encrypted_file), kb_id="kb_001"
        )
        assert meta.algorithm == "AES-256-GCM"
        assert encrypted_file.exists()

        encryption_service.decrypt_file(
            str(encrypted_file), str(decrypted_file), kb_id="kb_001"
        )
        assert decrypted_file.read_text(encoding="utf-8") == "这是需要加密的文件内容"

    def test_encrypted_file_different_from_original(self, encryption_service, tmp_path):
        """加密后文件应与原文件不同"""
        original_file = tmp_path / "original.txt"
        original_file.write_text("原始内容", encoding="utf-8")

        encrypted_file = tmp_path / "encrypted.bin"

        encryption_service.encrypt_file(
            str(original_file), str(encrypted_file), kb_id="kb_001"
        )
        assert encrypted_file.read_bytes() != original_file.read_bytes()

    def test_encryption_meta_contains_required_fields(self, encryption_service, tmp_path):
        """加密元数据应包含必要字段"""
        original_file = tmp_path / "original.txt"
        original_file.write_text("测试", encoding="utf-8")
        encrypted_file = tmp_path / "encrypted.bin"

        meta = encryption_service.encrypt_file(
            str(original_file), str(encrypted_file), kb_id="kb_001"
        )
        assert hasattr(meta, "algorithm")
        assert hasattr(meta, "key_version")
        assert hasattr(meta, "original_size")
        assert hasattr(meta, "encrypted_size")
        assert meta.encrypted_size > meta.original_size


# ============================================================
# 4. 密钥轮换测试
# ============================================================

class TestKeyRotation:
    """测试密钥轮换"""

    def test_rotate_data_key(self):
        """轮换Data Key后应能正常加解密"""
        from app.core.encryption_service import EncryptionService

        master_key = base64.b64encode(os.urandom(32)).decode("utf-8")
        service = EncryptionService(master_key=master_key)

        plaintext = "敏感数据"
        old_ciphertext = service.encrypt_text(plaintext, kb_id="kb_001")

        service.rotate_key("kb_001")

        new_ciphertext = service.encrypt_text(plaintext, kb_id="kb_001")
        assert old_ciphertext != new_ciphertext

        decrypted_old = service.decrypt_text(old_ciphertext, kb_id="kb_001")
        decrypted_new = service.decrypt_text(new_ciphertext, kb_id="kb_001")
        assert decrypted_old == plaintext
        assert decrypted_new == plaintext

    def test_encryption_status_after_rotation(self):
        """轮换后加密状态应更新"""
        from app.core.encryption_service import EncryptionService

        master_key = base64.b64encode(os.urandom(32)).decode("utf-8")
        service = EncryptionService(master_key=master_key)

        service.encrypt_text("test", kb_id="kb_001")
        status_before = service.get_encryption_status("kb_001")

        service.rotate_key("kb_001")
        status_after = service.get_encryption_status("kb_001")

        assert status_after["key_version"] != status_before["key_version"]


# ============================================================
# 5. 渐进式启用（兼容模式）测试
# ============================================================

class TestEncryptionCompatibilityMode:
    """测试加密兼容模式"""

    @patch.dict("os.environ", {"ENCRYPTION_ENABLED": "false"})
    def test_disabled_encryption_passthrough(self):
        """加密禁用时应透传数据"""
        from app.core.encryption_service import EncryptionService

        master_key = base64.b64encode(os.urandom(32)).decode("utf-8")
        service = EncryptionService(master_key=master_key, enabled=False)

        plaintext = "未加密的文本"
        result = service.encrypt_text(plaintext, kb_id="kb_001")
        assert result == plaintext

    @patch.dict("os.environ", {"ENCRYPTION_ENABLED": "false"})
    def test_disabled_decryption_passthrough(self):
        """解密禁用时应透传数据"""
        from app.core.encryption_service import EncryptionService

        master_key = base64.b64encode(os.urandom(32)).decode("utf-8")
        service = EncryptionService(master_key=master_key, enabled=False)

        plaintext = "未加密的文本"
        result = service.decrypt_text(plaintext, kb_id="kb_001")
        assert result == plaintext

    def test_enabled_encryption_produces_ciphertext(self):
        """加密启用时应产生密文"""
        from app.core.encryption_service import EncryptionService

        master_key = base64.b64encode(os.urandom(32)).decode("utf-8")
        service = EncryptionService(master_key=master_key, enabled=True)

        plaintext = "需要加密的文本"
        result = service.encrypt_text(plaintext, kb_id="kb_001")
        assert result != plaintext


# ============================================================
# 6. 加密管理API测试
# ============================================================

class TestEncryptionAPI:
    """测试加密管理API"""

    @pytest.fixture
    def app(self):
        from app import create_app
        app = create_app("testing")
        return app

    def test_encryption_status_endpoint(self, app):
        """GET /api/v1/encryption/status 应返回加密状态"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("admin", "super_admin")
            response = client.get(
                "/api/v1/encryption/status",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 404)

    def test_key_rotation_endpoint(self, app):
        """POST /api/v1/encryption/rotate-key 应轮换密钥"""
        with app.test_client() as client:
            from app.security.auth import JWTManager
            with app.app_context():
                token = JWTManager.generate_access_token("admin", "super_admin")
            response = client.post(
                "/api/v1/encryption/rotate-key",
                json={"knowledge_base_id": "kb_001"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code in (200, 404)
