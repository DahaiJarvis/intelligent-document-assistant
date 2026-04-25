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
        logger.info("BM25Index initialized")

    def build_index(self, knowledge_base_id: str, documents: List[Dict[str, Any]]) -> None:
        """
        构建BM25索引

        Args:
            knowledge_base_id: 知识库ID
            documents: 文档列表，每个包含id和content
        """
        corpus = {}
        doc_lengths = {}
        df = defaultdict(int)
        total_length = 0

        for doc in documents:
            doc_id = doc["id"]
            tokens = self._tokenize(doc.get("content", ""))
            corpus[doc_id] = tokens
            doc_lengths[doc_id] = len(tokens)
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
    ) -> List[Dict[str, Any]]:
        """
        BM25检索 - 基于关键词匹配查找相关文档

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回最相关的K个结果

        Returns:
            检索结果列表，包含id、score、source
        """
        index = self._indexes.get(knowledge_base_id)
        if index is None:
            logger.warning("BM25 index not found for kb_%s", knowledge_base_id)
            return []

        query_tokens = self._tokenize(query)
        if not query_tokens:
            return []

        scores = {}
        corpus = index["corpus"]
        doc_lengths = index["doc_lengths"]
        idf = index["idf"]
        avgdl = index["avgdl"]

        for doc_id, doc_tokens in corpus.items():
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
            {"id": doc_id, "score": score, "source": "bm25"}
            for doc_id, score in sorted_results
        ]

    def add_documents(self, knowledge_base_id: str, documents: List[Dict[str, Any]]) -> None:
        index = self._indexes.get(knowledge_base_id)
        if index is None:
            self.build_index(knowledge_base_id, documents)
            return

        corpus = index["corpus"]
        doc_lengths = index["doc_lengths"]
        df = defaultdict(int)
        for term, idf_val in index["idf"].items():
            for doc_tokens in corpus.values():
                if term in doc_tokens:
                    df[term] += 1

        for doc in documents:
            doc_id = doc["id"]
            tokens = self._tokenize(doc.get("content", ""))
            corpus[doc_id] = tokens
            doc_lengths[doc_id] = len(tokens)

            seen_terms = set(tokens)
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

    def delete_documents(self, knowledge_base_id: str, document_ids: List[str]) -> None:
        index = self._indexes.get(knowledge_base_id)
        if index is None:
            return
        for doc_id in document_ids:
            index["corpus"].pop(doc_id, None)
            index["doc_lengths"].pop(doc_id, None)

    def delete_index(self, knowledge_base_id: str) -> None:
        self._indexes.pop(knowledge_base_id, None)

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        text = text.lower()
        tokens = re.findall(r"[\w]+", text)
        return tokens
