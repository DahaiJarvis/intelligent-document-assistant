import pytest
from unittest.mock import MagicMock, patch
from app.core.vector_store import VectorStore, MockChromaClient, MockCollection


class TestVectorStore:
    """向量存储测试 - 验证向量索引的增删查功能"""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.store = VectorStore()
        self.store.initialize()
        self.store._client = MockChromaClient()
        self.store._collections = {}

    def test_get_or_create_collection(self):
        collection = self.store.get_or_create_collection("test_kb_001")
        assert collection is not None
        assert "test_kb_001" in self.store._collections

    def test_get_or_create_collection_cached(self):
        col1 = self.store.get_or_create_collection("test_kb_002")
        col2 = self.store.get_or_create_collection("test_kb_002")
        assert col1 is col2

    def test_add_documents(self):
        documents = [
            {
                "id": "doc_1",
                "embedding": [0.1] * 10,
                "content": "测试文档1",
                "metadata": {"source": "test"},
            },
            {
                "id": "doc_2",
                "embedding": [0.2] * 10,
                "content": "测试文档2",
                "metadata": {"source": "test"},
            },
        ]
        count = self.store.add_documents("test_kb_003", documents)
        assert count == 2

    def test_add_documents_empty_list(self):
        count = self.store.add_documents("test_kb_004", [])
        assert count == 0

    def test_add_documents_with_non_string_metadata(self):
        documents = [
            {
                "id": "doc_meta",
                "embedding": [0.1] * 10,
                "content": "测试",
                "metadata": {"list_value": [1, 2, 3], "dict_value": {"k": "v"}, "normal": "ok"},
            },
        ]
        count = self.store.add_documents("test_kb_meta", documents)
        assert count == 1

    def test_delete_documents(self):
        documents = [
            {"id": "del_1", "embedding": [0.1] * 10, "content": "待删除", "metadata": {}},
        ]
        self.store.add_documents("test_kb_del", documents)
        result = self.store.delete_documents("test_kb_del", ["del_1"])
        assert result is True

    def test_delete_documents_empty_ids(self):
        result = self.store.delete_documents("test_kb_del_empty", [])
        assert result is True

    def test_search_returns_results(self):
        documents = [
            {"id": "search_1", "embedding": [0.1] * 10, "content": "搜索测试", "metadata": {}},
        ]
        self.store.add_documents("test_kb_search", documents)
        results = self.store.search("test_kb_search", [0.1] * 10, top_k=5)
        assert isinstance(results, list)

    def test_search_with_metadata_filter(self):
        documents = [
            {"id": "filter_1", "embedding": [0.1] * 10, "content": "过滤测试", "metadata": {"category": "tech"}},
        ]
        self.store.add_documents("test_kb_filter", documents)
        results = self.store.search(
            "test_kb_filter", [0.1] * 10, top_k=5,
            filter_metadata={"category": "tech"},
        )
        assert isinstance(results, list)

    def test_delete_collection(self):
        self.store.get_or_create_collection("test_kb_delete_col")
        assert "test_kb_delete_col" in self.store._collections
        result = self.store.delete_collection("test_kb_delete_col")
        assert result is True
        assert "test_kb_delete_col" not in self.store._collections

    def test_get_collection_count(self):
        documents = [
            {"id": f"count_{i}", "embedding": [0.1] * 10, "content": f"文档{i}", "metadata": {}}
            for i in range(3)
        ]
        self.store.add_documents("test_kb_count", documents)
        count = self.store.get_collection_count("test_kb_count")
        assert count == 3

    def test_configure_persist_dir(self):
        self.store.configure(persist_dir="/tmp/test_chroma")
        assert self.store._persist_dir == "/tmp/test_chroma"


class TestMockChromaClient:
    """Mock ChromaDB客户端测试 - 验证测试替身行为正确"""

    def test_get_or_create_collection(self):
        client = MockChromaClient()
        collection = client.get_or_create_collection("test", metadata={"hnsw:space": "cosine"})
        assert collection is not None

    def test_delete_collection_no_error(self):
        client = MockChromaClient()
        client.delete_collection("nonexistent")


class TestMockCollection:
    """Mock Collection测试 - 验证测试替身的CRUD行为"""

    def test_upsert_and_count(self):
        collection = MockCollection("test")
        collection.upsert(
            ids=["1", "2"],
            embeddings=[[0.1], [0.2]],
            documents=["doc1", "doc2"],
            metadatas=[{}, {}],
        )
        assert collection.count() == 2

    def test_delete(self):
        collection = MockCollection("test")
        collection.upsert(
            ids=["1", "2"],
            embeddings=[[0.1], [0.2]],
            documents=["doc1", "doc2"],
            metadatas=[{}, {}],
        )
        collection.delete(ids=["1"])
        assert collection.count() == 1

    def test_query_returns_format(self):
        collection = MockCollection("test")
        collection.upsert(
            ids=["1"],
            embeddings=[[0.1]],
            documents=["doc1"],
            metadatas=[{}],
        )
        results = collection.query(query_embeddings=[[0.1]], n_results=1)
        assert "ids" in results
        assert "documents" in results
        assert "metadatas" in results
        assert "distances" in results

    def test_query_empty_collection(self):
        collection = MockCollection("test")
        results = collection.query(query_embeddings=[[0.1]], n_results=5)
        assert results["ids"] == [[]]
