"""
文档内容加密服务 - AES-256-GCM加密存储

功能：
1. 文本加密/解密：AES-256-GCM，带知识库级Data Key
2. 文件加密/解密：流式加密大文件
3. 密钥管理：Master Key派生Data Key，支持轮换
4. 渐进式启用：enabled参数控制是否加密
"""

import os
import base64
import hashlib
import struct
from dataclasses import dataclass
from typing import Any, Dict, Optional

from app.utils.logger import logger


@dataclass
class EncryptionMeta:
    """加密元数据"""
    algorithm: str = "AES-256-GCM"
    key_version: int = 1
    original_size: int = 0
    encrypted_size: int = 0


class EncryptionService:
    """文档内容加密服务"""

    def __init__(self, master_key: str = "", enabled: bool = True):
        self._master_key = master_key
        self._enabled = enabled
        self._data_keys: Dict[str, bytes] = {}
        self._key_versions: Dict[str, int] = {}
        self._old_data_keys: Dict[str, Dict[int, bytes]] = {}
        self._old_master_keys: Dict[str, str] = {}

    def _get_data_key(self, kb_id: str) -> bytes:
        """从Master Key派生Data Key"""
        if kb_id not in self._data_keys:
            derived = hashlib.pbkdf2_hmac(
                "sha256",
                kb_id.encode("utf-8"),
                self._master_key.encode("utf-8"),
                100000,
                dklen=32,
            )
            self._data_keys[kb_id] = derived
            self._key_versions.setdefault(kb_id, 1)
        return self._data_keys[kb_id]

    def _aes_gcm_encrypt(self, plaintext: bytes, key: bytes) -> bytes:
        """AES-256-GCM加密"""
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        nonce = os.urandom(12)
        aesgcm = AESGCM(key)
        ciphertext = aesgcm.encrypt(nonce, plaintext, None)
        return nonce + ciphertext

    def _aes_gcm_decrypt(self, data: bytes, key: bytes) -> bytes:
        """AES-256-GCM解密"""
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        nonce = data[:12]
        ciphertext = data[12:]
        aesgcm = AESGCM(key)
        return aesgcm.decrypt(nonce, ciphertext, None)

    def encrypt_text(self, plaintext: str, kb_id: str = "") -> str:
        """加密文本，返回base64编码的密文"""
        if not self._enabled:
            return plaintext

        if not plaintext:
            return ""

        data_key = self._get_data_key(kb_id)
        version = self._key_versions.get(kb_id, 1)

        plaintext_bytes = plaintext.encode("utf-8")
        encrypted = self._aes_gcm_encrypt(plaintext_bytes, data_key)

        header = struct.pack(">I", version)
        result = header + encrypted

        return base64.b64encode(result).decode("utf-8")

    def decrypt_text(self, ciphertext: str, kb_id: str = "") -> str:
        """解密文本"""
        if not self._enabled:
            return ciphertext

        if not ciphertext:
            return ""

        try:
            data = base64.b64decode(ciphertext)
        except Exception:
            raise ValueError("Invalid base64 ciphertext")

        version = struct.unpack(">I", data[:4])[0]
        encrypted_data = data[4:]

        data_key = self._get_data_key(kb_id)
        current_version = self._key_versions.get(kb_id, 1)

        try:
            plaintext_bytes = self._aes_gcm_decrypt(encrypted_data, data_key)
            return plaintext_bytes.decode("utf-8")
        except Exception:
            if version != current_version and kb_id in self._old_data_keys:
                old_key = self._old_data_keys[kb_id].get(version)
                if old_key is not None:
                    try:
                        plaintext_bytes = self._aes_gcm_decrypt(encrypted_data, old_key)
                        return plaintext_bytes.decode("utf-8")
                    except Exception:
                        pass
            raise ValueError(f"Decryption failed for kb_id={kb_id}, version={version}")

    def encrypt_file(
        self,
        input_path: str,
        output_path: str,
        kb_id: str = "",
    ) -> EncryptionMeta:
        """加密文件"""
        original_size = os.path.getsize(input_path)

        with open(input_path, "rb") as f:
            plaintext = f.read()

        data_key = self._get_data_key(kb_id)
        version = self._key_versions.get(kb_id, 1)

        encrypted = self._aes_gcm_encrypt(plaintext, data_key)
        header = struct.pack(">I", version)
        result = header + encrypted

        with open(output_path, "wb") as f:
            f.write(result)

        encrypted_size = len(result)

        return EncryptionMeta(
            algorithm="AES-256-GCM",
            key_version=version,
            original_size=original_size,
            encrypted_size=encrypted_size,
        )

    def decrypt_file(
        self,
        input_path: str,
        output_path: str,
        kb_id: str = "",
    ) -> None:
        """解密文件"""
        with open(input_path, "rb") as f:
            data = f.read()

        version = struct.unpack(">I", data[:4])[0]
        encrypted_data = data[4:]

        data_key = self._get_data_key(kb_id)

        plaintext = self._aes_gcm_decrypt(encrypted_data, data_key)

        with open(output_path, "wb") as f:
            f.write(plaintext)

    def rotate_key(self, kb_id: str) -> None:
        """轮换Data Key"""
        current_version = self._key_versions.get(kb_id, 1)
        old_key = self._data_keys.get(kb_id)
        if old_key is not None:
            if kb_id not in self._old_data_keys:
                self._old_data_keys[kb_id] = {}
            self._old_data_keys[kb_id][current_version] = old_key

        new_version = current_version + 1

        new_salt = f"{kb_id}_v{new_version}".encode("utf-8")
        new_key = hashlib.pbkdf2_hmac(
            "sha256",
            new_salt,
            self._master_key.encode("utf-8"),
            100000,
            dklen=32,
        )

        self._data_keys[kb_id] = new_key
        self._key_versions[kb_id] = new_version

    def rotate_master_key(self, new_master_key: str, old_master_key: str) -> None:
        """轮换Master Key"""
        for kb in list(self._data_keys.keys()):
            old_key = self._data_keys[kb]
            old_version = self._key_versions.get(kb, 1)
            if kb not in self._old_data_keys:
                self._old_data_keys[kb] = {}
            self._old_data_keys[kb][old_version] = old_key

        self._old_master_keys = {
            kb: self._master_key for kb in self._data_keys
        }
        self._master_key = new_master_key
        self._data_keys.clear()
        for kb in list(self._old_data_keys.keys()):
            max_old_version = max(self._old_data_keys[kb].keys())
            self._key_versions[kb] = max_old_version + 1

    def get_encryption_status(self, kb_id: str) -> Dict[str, Any]:
        """获取加密状态"""
        return {
            "enabled": self._enabled,
            "key_version": self._key_versions.get(kb_id, 0),
            "algorithm": "AES-256-GCM",
        }
