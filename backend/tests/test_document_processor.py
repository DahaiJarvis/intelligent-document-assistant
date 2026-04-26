import os
import tempfile
import pytest
from app.core.document_processor import DocumentProcessor


class TestDocumentProcessor:
    """文档处理器测试 - 验证文档解析、分块和增量检测功能"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.processor = DocumentProcessor()
        self.processor.initialize()

    def test_parse_text_file(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
            f.write("这是一个测试文档。\n包含多行内容。")
            f.flush()
            result = self.processor.parse_document(f.name)
            assert "text" in result
            assert "测试文档" in result["text"]
            assert "content_hash" in result
            assert result["metadata"]["file_type"] == "txt"
        os.unlink(f.name)

    def test_parse_markdown_file(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False, encoding="utf-8") as f:
            f.write("# 标题\n\n段落内容")
            f.flush()
            result = self.processor.parse_document(f.name)
            assert "标题" in result["text"]
            assert result["metadata"]["file_type"] == "md"
        os.unlink(f.name)

    def test_parse_csv_file(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8") as f:
            f.write("姓名,年龄\n张三,25\n李四,30")
            f.flush()
            result = self.processor.parse_document(f.name)
            assert "张三" in result["text"]
            assert result["metadata"]["file_type"] == "csv"
        os.unlink(f.name)

    def test_parse_nonexistent_file_raises_error(self):
        with pytest.raises(FileNotFoundError):
            self.processor.parse_document("/nonexistent/file.txt")

    def test_parse_unsupported_type_raises_error(self):
        with tempfile.NamedTemporaryFile(suffix=".xyz", delete=False) as f:
            f.write(b"test")
        with pytest.raises(ValueError, match="Unsupported file type"):
            self.processor.parse_document(f.name, file_type="xyz")
        os.unlink(f.name)

    def test_chunk_by_semantic(self):
        text = "这是第一句话。这是第二句话。这是第三句话。" * 50
        chunks = self.processor.chunk_text(text, strategy="by_semantic", chunk_size=200)
        assert len(chunks) > 1
        for chunk in chunks:
            assert "content" in chunk
            assert "content_hash" in chunk
            assert "chunk_index" in chunk

    def test_chunk_by_paragraph(self):
        text = "第一段内容。\n\n第二段内容。\n\n第三段内容。"
        chunks = self.processor.chunk_text(text, strategy="by_paragraph", chunk_size=100)
        assert len(chunks) >= 1
        for chunk in chunks:
            assert "content" in chunk

    def test_chunk_by_sentence(self):
        text = "第一句话。第二句话。第三句话。第四句话。"
        chunks = self.processor.chunk_text(text, strategy="by_sentence", chunk_size=20)
        assert len(chunks) >= 1

    def test_chunk_by_title(self):
        text = "# 第一章\n内容1\n\n# 第二章\n内容2\n\n# 第三章\n内容3"
        chunks = self.processor.chunk_text(text, strategy="by_title", chunk_size=200)
        assert len(chunks) >= 1

    def test_chunk_empty_text_returns_empty(self):
        chunks = self.processor.chunk_text("")
        assert chunks == []

    def test_chunk_whitespace_text_returns_empty(self):
        chunks = self.processor.chunk_text("   \n  \t  ")
        assert chunks == []

    def test_chunk_preserves_metadata(self):
        text = "这是一段测试文本。" * 20
        metadata = {"file_path": "/test.txt", "file_type": "txt"}
        chunks = self.processor.chunk_text(text, metadata=metadata)
        for chunk in chunks:
            assert chunk["metadata"]["file_path"] == "/test.txt"
            assert chunk["metadata"]["file_type"] == "txt"

    def test_chunk_index_sequential(self):
        text = "这是一段测试文本，用于验证分块索引是否连续。" * 30
        chunks = self.processor.chunk_text(text, chunk_size=100)
        for i, chunk in enumerate(chunks):
            assert chunk["chunk_index"] == i

    def test_detect_changes_all_unchanged(self):
        old_chunks = [
            {"content": "内容A", "content_hash": "hash_a"},
            {"content": "内容B", "content_hash": "hash_b"},
        ]
        new_chunks = [
            {"content": "内容A", "content_hash": "hash_a"},
            {"content": "内容B", "content_hash": "hash_b"},
        ]
        result = self.processor.detect_changes(old_chunks, new_chunks)
        assert len(result["unchanged"]) == 2
        assert len(result["added"]) == 0
        assert len(result["modified"]) == 0
        assert len(result["deleted"]) == 0

    def test_detect_changes_with_additions(self):
        old_chunks = [{"content": "内容A", "content_hash": "hash_a"}]
        new_chunks = [
            {"content": "内容A", "content_hash": "hash_a"},
            {"content": "内容B", "content_hash": "hash_b"},
        ]
        result = self.processor.detect_changes(old_chunks, new_chunks)
        assert len(result["unchanged"]) == 1
        assert len(result["added"]) == 1

    def test_detect_changes_with_deletions(self):
        old_chunks = [
            {"content": "内容A", "content_hash": "hash_a"},
            {"content": "内容B", "content_hash": "hash_b"},
        ]
        new_chunks = [{"content": "内容A", "content_hash": "hash_a"}]
        result = self.processor.detect_changes(old_chunks, new_chunks)
        assert len(result["unchanged"]) == 1
        assert len(result["deleted"]) == 1

    def test_detect_changes_with_modifications(self):
        old_chunks = [
            {"content": "原始内容A", "content_hash": "hash_old_a"},
            {"content": "原始内容B", "content_hash": "hash_old_b"},
        ]
        new_chunks = [
            {"content": "修改后内容A，但保留了部分原始内容A的词汇", "content_hash": "hash_new_a"},
            {"content": "原始内容B", "content_hash": "hash_old_b"},
        ]
        result = self.processor.detect_changes(old_chunks, new_chunks)
        assert len(result["unchanged"]) >= 1

    def test_detect_changes_empty_inputs(self):
        result = self.processor.detect_changes([], [])
        assert len(result["added"]) == 0
        assert len(result["deleted"]) == 0

    def test_content_hash_deterministic(self):
        text = "确定性哈希测试"
        hash1 = self.processor.parse_document.__wrapped__ if hasattr(self.processor.parse_document, '__wrapped__') else None
        from app.utils.helpers import generate_hash
        assert generate_hash(text) == generate_hash(text)

    def test_configure_parameters(self):
        self.processor.configure(chunk_size=256, chunk_overlap=20, similarity_threshold=0.7)
        assert self.processor._chunk_size == 256
        assert self.processor._chunk_overlap == 20
        assert self.processor._similarity_threshold == 0.7

    def test_clean_text_normalizes_whitespace(self):
        result = self.processor._clean_text("  多余   空格  \x00测试  ")
        assert "\x00" not in result
        assert "  " not in result

    def test_split_sentences(self):
        text = "第一句。第二句！第三句？第四句；"
        sentences = self.processor._split_sentences(text)
        assert len(sentences) >= 4

    def test_compute_text_similarity_identical(self):
        score = self.processor._compute_text_similarity("相同文本", "相同文本")
        assert score == 1.0

    def test_compute_text_similarity_disjoint(self):
        score = self.processor._compute_text_similarity("苹果香蕉", "桌子椅子")
        assert score == 0.0

    def test_compute_text_similarity_empty(self):
        score = self.processor._compute_text_similarity("", "内容")
        assert score == 0.0
