import pytest
from app.utils.helpers import (
    generate_hash,
    sanitize_filename,
    truncate_text,
    extract_file_extension,
    is_allowed_file,
    safe_int,
    safe_float,
)
from app.utils.cache import LRUCache


class TestHelpers:
    """工具函数测试 - 验证通用辅助函数的正确性"""

    def test_generate_hash_deterministic(self):
        assert generate_hash("test") == generate_hash("test")

    def test_generate_hash_different_inputs(self):
        assert generate_hash("a") != generate_hash("b")

    def test_generate_hash_empty_string(self):
        result = generate_hash("")
        assert isinstance(result, str)
        assert len(result) == 64

    def test_sanitize_filename_normal(self):
        assert sanitize_filename("hello.txt") == "hello.txt"

    def test_sanitize_filename_removes_special_chars(self):
        result = sanitize_filename("file<>:|?*.txt")
        assert "<" not in result
        assert ">" not in result

    def test_sanitize_filename_empty(self):
        assert sanitize_filename("") == "unnamed"

    def test_sanitize_filename_long(self):
        result = sanitize_filename("a" * 300)
        assert len(result) <= 255

    def test_truncate_text_short(self):
        assert truncate_text("short", max_length=100) == "short"

    def test_truncate_text_long(self):
        result = truncate_text("a" * 200, max_length=100)
        assert len(result) == 100
        assert result.endswith("...")

    def test_truncate_text_custom_suffix(self):
        result = truncate_text("a" * 200, max_length=100, suffix="…")
        assert result.endswith("…")

    def test_extract_file_extension(self):
        assert extract_file_extension("test.pdf") == "pdf"
        assert extract_file_extension("archive.tar.gz") == "gz"
        assert extract_file_extension("noext") is None

    def test_is_allowed_file(self):
        assert is_allowed_file("test.pdf", {"pdf", "docx"}) is True
        assert is_allowed_file("test.exe", {"pdf", "docx"}) is False
        assert is_allowed_file("noext", {"pdf"}) is False

    def test_safe_int_valid(self):
        assert safe_int("42") == 42
        assert safe_int(42) == 42

    def test_safe_int_invalid(self):
        assert safe_int("abc", default=-1) == -1
        assert safe_int(None, default=0) == 0

    def test_safe_float_valid(self):
        assert safe_float("3.14") == 3.14
        assert safe_float(3.14) == 3.14

    def test_safe_float_invalid(self):
        assert safe_float("abc", default=-1.0) == -1.0
        assert safe_float(None, default=0.0) == 0.0


class TestLRUCache:
    """LRU缓存测试 - 验证缓存淘汰策略和TTL过期机制"""

    def test_put_and_get(self):
        cache = LRUCache(capacity=10, ttl=None)
        cache.put("key1", "value1")
        assert cache.get("key1") == "value1"

    def test_get_nonexistent_key(self):
        cache = LRUCache(capacity=10, ttl=None)
        assert cache.get("missing") is None

    def test_eviction_policy(self):
        cache = LRUCache(capacity=3, ttl=None)
        cache.put("a", 1)
        cache.put("b", 2)
        cache.put("c", 3)
        cache.put("d", 4)
        assert cache.get("a") is None
        assert cache.get("b") == 2
        assert cache.get("c") == 3
        assert cache.get("d") == 4

    def test_update_moves_to_end(self):
        cache = LRUCache(capacity=3, ttl=None)
        cache.put("a", 1)
        cache.put("b", 2)
        cache.put("c", 3)
        cache.get("a")
        cache.put("d", 4)
        assert cache.get("a") == 1
        assert cache.get("b") is None

    def test_overwrite_value(self):
        cache = LRUCache(capacity=10, ttl=None)
        cache.put("key", "old")
        cache.put("key", "new")
        assert cache.get("key") == "new"

    def test_invalidate(self):
        cache = LRUCache(capacity=10, ttl=None)
        cache.put("key", "value")
        cache.invalidate("key")
        assert cache.get("key") is None

    def test_clear(self):
        cache = LRUCache(capacity=10, ttl=None)
        cache.put("a", 1)
        cache.put("b", 2)
        cache.clear()
        assert cache.size() == 0
        assert cache.get("a") is None

    def test_size(self):
        cache = LRUCache(capacity=10, ttl=None)
        assert cache.size() == 0
        cache.put("a", 1)
        assert cache.size() == 1
        cache.put("b", 2)
        assert cache.size() == 2

    def test_ttl_expiration(self):
        cache = LRUCache(capacity=10, ttl=1)
        cache.put("key", "value")
        assert cache.get("key") == "value"
        import time
        time.sleep(1.1)
        assert cache.get("key") is None

    def test_minimum_capacity(self):
        cache = LRUCache(capacity=0, ttl=None)
        assert cache._capacity == 1
