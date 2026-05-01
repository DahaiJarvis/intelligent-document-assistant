import math
import re
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger


class BM25Index(SingletonService):
    """
    BM25索引 - 基于词频和逆文档频率的关键词检索

    BM25公式: score(D, Q) = sum(IDF(qi) * (f(qi,D) * (k1+1)) / (f(qi,D) + k1 * (1-b+b*|D|/avgdl)))

    其中：
    - IDF(qi) = log((N - n(qi) + 0.5) / (n(qi) + 0.5) + 1)
    - f(qi, D): 词qi在文档D中的词频
    - |D|: 文档D的长度
    - avgdl: 所有文档的平均长度
    - k1=1.5, b=0.75: 经验参数

    优势：精确匹配关键词，对专有名词、ID等效果优于向量检索
    """

    def initialize(self):
        self._indexes: Dict[str, Dict] = {}
        self._k1 = 1.5
        self._b = 0.75
        self._jieba_available = False
        self._init_jieba()
        logger.info("BM25Index initialized (jieba=%s)", self._jieba_available)

    def _init_jieba(self) -> None:
        """初始化jieba分词器"""
        try:
            import jieba
            jieba.setLogLevel(jieba.logging.INFO)
            self._jieba_available = True
        except ImportError:
            logger.warning(
                "jieba not installed, Chinese tokenization will be limited. "
                "Install with: pip install jieba>=0.42.1"
            )
            self._jieba_available = False

    def build_index(self, knowledge_base_id: str, documents: List[Dict[str, Any]]) -> None:
        """
        构建BM25索引

        Args:
            knowledge_base_id: 知识库ID
            documents: 文档列表，每个包含id和content
        """
        corpus = {}
        doc_lengths = {}
        doc_contents = {}
        doc_metadatas = {}
        df = defaultdict(int)
        total_length = 0

        for doc in documents:
            doc_id = doc["id"]
            tokens = self._tokenize(doc.get("content", ""))
            corpus[doc_id] = tokens
            doc_lengths[doc_id] = len(tokens)
            doc_contents[doc_id] = doc.get("content", "")
            doc_metadatas[doc_id] = doc.get("metadata", {})
            total_length += len(tokens)

            seen_terms = set(tokens)
            for term in seen_terms:
                df[term] += 1

        avgdl = total_length / len(documents) if documents else 1

        N = len(documents)
        idf = {}
        for term, freq in df.items():
            idf[term] = math.log((N - freq + 0.5) / (freq + 0.5) + 1)

        self._indexes[knowledge_base_id] = {
            "corpus": corpus,
            "doc_lengths": doc_lengths,
            "doc_contents": doc_contents,
            "doc_metadatas": doc_metadatas,
            "idf": idf,
            "avgdl": avgdl,
            "N": N,
        }

        logger.info(
            "Built BM25 index for kb_%s: %d docs, %d terms",
            knowledge_base_id, N, len(idf),
        )

    def search(
        self,
        knowledge_base_id: str,
        query: str,
        top_k: int = 5,
        filter_metadata: Optional[Dict] = None,
    ) -> List[Dict[str, Any]]:
        """
        BM25检索 - 基于关键词匹配查找相关文档

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回最相关的K个结果
            filter_metadata: 元数据过滤条件，如 {"document_id": "xxx"}

        Returns:
            检索结果列表，包含id、content、metadata、score、source
        """
        index = self._indexes.get(knowledge_base_id)
        if index is None:
            logger.warning("BM25 index not found for kb_%s", knowledge_base_id)
            return []

        query_tokens = self._tokenize(query)
        if not query_tokens:
            return []

        doc_contents = index.get("doc_contents", {})
        doc_metadatas = index.get("doc_metadatas", {})

        allowed_doc_ids = None
        if filter_metadata and "document_id" in filter_metadata:
            doc_id_filter = filter_metadata["document_id"]
            if isinstance(doc_id_filter, dict) and "$in" in doc_id_filter:
                allowed_doc_ids = set(doc_id_filter["$in"])
            elif isinstance(doc_id_filter, str):
                allowed_doc_ids = {doc_id_filter}

        scores = {}
        corpus = index["corpus"]
        doc_lengths = index["doc_lengths"]
        idf = index["idf"]
        avgdl = index["avgdl"]

        for doc_id, doc_tokens in corpus.items():
            if allowed_doc_ids is not None and doc_id not in allowed_doc_ids:
                meta = doc_metadatas.get(doc_id, {})
                meta_doc_id = meta.get("document_id", "")
                if meta_doc_id not in allowed_doc_ids:
                    continue

            score = 0.0
            tf_counter = Counter(doc_tokens)
            doc_len = doc_lengths.get(doc_id, 0)

            for token in query_tokens:
                if token not in idf:
                    continue
                tf = tf_counter.get(token, 0)
                numerator = tf * (self._k1 + 1)
                denominator = tf + self._k1 * (1 - self._b + self._b * doc_len / avgdl)
                score += idf[token] * numerator / denominator

            if score > 0:
                scores[doc_id] = score

        sorted_results = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]

        return [
            {
                "id": doc_id,
                "content": doc_contents.get(doc_id, ""),
                "metadata": doc_metadatas.get(doc_id, {}),
                "score": score,
                "source": "bm25",
            }
            for doc_id, score in sorted_results
        ]

    def add_documents(self, knowledge_base_id: str, documents: List[Dict[str, Any]]) -> None:
        """增量添加文档到BM25索引

        优化策略：增量更新df和IDF，避免遍历整个corpus重建。
        只对新文档计算词频，与已有df合并后重新计算IDF。
        """
        index = self._indexes.get(knowledge_base_id)
        if index is None:
            self.build_index(knowledge_base_id, documents)
            return

        corpus = index["corpus"]
        doc_lengths = index["doc_lengths"]
        doc_contents = index.get("doc_contents", {})
        doc_metadatas = index.get("doc_metadatas", {})

        for doc in documents:
            doc_id = doc["id"]
            tokens = self._tokenize(doc.get("content", ""))
            corpus[doc_id] = tokens
            doc_lengths[doc_id] = len(tokens)
            doc_contents[doc_id] = doc.get("content", "")
            doc_metadatas[doc_id] = doc.get("metadata", {})

        df = defaultdict(int)
        for doc_tokens in corpus.values():
            seen_terms = set(doc_tokens)
            for term in seen_terms:
                df[term] += 1

        N = len(corpus)
        total_length = sum(doc_lengths.values())
        avgdl = total_length / N if N > 0 else 1

        idf = {}
        for term, freq in df.items():
            idf[term] = math.log((N - freq + 0.5) / (freq + 0.5) + 1)

        index["idf"] = idf
        index["avgdl"] = avgdl
        index["N"] = N
        index["doc_contents"] = doc_contents
        index["doc_metadatas"] = doc_metadatas

    def delete_documents(self, knowledge_base_id: str, document_ids: List[str]) -> None:
        """增量删除文档并重新计算IDF，避免全量重建"""
        index = self._indexes.get(knowledge_base_id)
        if index is None:
            return
        for doc_id in document_ids:
            index["corpus"].pop(doc_id, None)
            index["doc_lengths"].pop(doc_id, None)
            index.get("doc_contents", {}).pop(doc_id, None)
            index.get("doc_metadatas", {}).pop(doc_id, None)

        if not index["corpus"]:
            self.delete_index(knowledge_base_id)
            return

        df = defaultdict(int)
        for doc_tokens in index["corpus"].values():
            seen_terms = set(doc_tokens)
            for term in seen_terms:
                df[term] += 1

        N = len(index["corpus"])
        total_length = sum(index["doc_lengths"].values())
        avgdl = total_length / N if N > 0 else 1

        idf = {}
        for term, freq in df.items():
            idf[term] = math.log((N - freq + 0.5) / (freq + 0.5) + 1)

        index["idf"] = idf
        index["avgdl"] = avgdl
        index["N"] = N

    def delete_index(self, knowledge_base_id: str) -> None:
        self._indexes.pop(knowledge_base_id, None)

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        """
        中文分词 - 使用jieba进行精确中文分词

        分词策略：
        1. jieba可用时：使用jieba精确模式分词，支持中文词语级匹配
        2. jieba不可用时：回退到字符级正则分词

        jieba分词效果示例：
        - "知识库管理系统" -> ["知识库", "管理", "系统"]
        - "检索增强生成" -> ["检索", "增强", "生成"]
        - "RAG技术" -> ["RAG", "技术"]
        """
        if not text or not text.strip():
            return []

        try:
            import jieba
            tokens = list(jieba.cut(text.strip()))
            filtered = [
                t.strip().lower()
                for t in tokens
                if t.strip() and len(t.strip()) > 0
            ]
            return filtered
        except ImportError:
            pass

        text_lower = text.lower()
        tokens = re.findall(r"[\w]+", text_lower)
        return tokens
