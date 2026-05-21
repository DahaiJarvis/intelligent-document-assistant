"""
BM25关键词索引模块

本模块实现了基于BM25算法的关键词检索，是向量检索的重要补充。

BM25公式: score(D, Q) = sum(IDF(qi) * (f(qi,D) * (k1+1)) / (f(qi,D) + k1 * (1-b+b*|D|/avgdl)))

其中：
- IDF(qi) = log((N - n(qi) + 0.5) / (n(qi) + 0.5) + 1)
- f(qi, D): 词qi在文档D中的词频
- |D|: 文档D的长度
- avgdl: 所有文档的平均长度
- k1=1.5, b=0.75: 经验参数

BM25与向量检索的互补性：
- 向量检索：擅长语义相似性匹配，但对专有名词、ID等精确匹配效果差
- BM25检索：擅长关键词精确匹配，对专有名词、ID等效果优于向量检索
- 两者通过RRF融合排序，取长补短

特性：
- 支持jieba中文分词
- 支持索引持久化到磁盘
- LRU缓存管理，避免内存溢出

使用示例：
    bm25 = BM25Index.get_instance()
    bm25.build_index("kb_123", [{"id": "doc_1", "content": "知识库管理系统"}])
    results = bm25.search("kb_123", "管理系统", top_k=5)
"""

import json
import math
import os
import re
import threading
from collections import Counter, OrderedDict, defaultdict
from typing import Any, Dict, List, Optional, Tuple

from app.services.base import SingletonService
from app.utils.logger import logger


class BM25Index(SingletonService):
    """
    BM25索引 - 基于词频和逆文档频率的关键词检索

    BM25是TF-IDF的改进版本，通过引入文档长度归一化因子，
    解决了TF-IDF对长文档的偏好问题。

    核心公式：
    score(D, Q) = sum(IDF(qi) * (f(qi,D) * (k1+1)) / (f(qi,D) + k1 * (1-b+b*|D|/avgdl)))

    参数说明：
    - k1: 控制词频饱和度的参数，默认1.5。值越大，词频对得分的影响越显著
    - b: 控制文档长度归一化的参数，默认0.75。值越大，长文档的惩罚越重

    索引结构：
    - corpus: {doc_id: [token1, token2, ...]} 分词后的文档内容
    - doc_lengths: {doc_id: length} 文档长度
    - df: {term: doc_freq} 词的文档频率
    - idf: {term: idf_value} 词的逆文档频率
    - avgdl: 平均文档长度
    - N: 文档总数
    """

    _MAX_CACHED_INDEXES = 30

    def initialize(self):
        """
        初始化BM25索引服务

        初始化内容：
        - _indexes: 知识库ID到索引数据的映射，使用OrderedDict实现LRU淘汰
        - _indexes_lock: 线程锁，保证多线程安全
        - _k1: BM25参数，控制词频饱和度
        - _b: BM25参数，控制文档长度归一化
        - _jieba_available: jieba分词器是否可用
        - _persist_dir: 索引持久化目录
        """
        self._indexes: OrderedDict[str, Dict] = OrderedDict()
        self._indexes_lock = threading.RLock()
        self._k1 = 1.5
        self._b = 0.75
        self._jieba_available = False
        self._persist_dir = "data/bm25_index"
        self._rebuild_lock = threading.Lock()
        self._rebuilding_kbs: set = set()
        self._init_jieba()
        logger.info("BM25Index initialized (jieba=%s)", self._jieba_available)

    def _init_jieba(self) -> None:
        """
        初始化jieba分词器

        jieba是Python中最流行的中文分词库，支持三种分词模式：
        - 精确模式：将句子最精确地切开，适合文本分析
        - 全模式：把句子中所有可以成词的词语都扫描出来，速度快但有冗余
        - 搜索引擎模式：在精确模式基础上，对长词再次切分

        本模块使用精确模式（jieba.cut默认模式）。
        """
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

        索引构建流程：
        1. 遍历所有文档，进行分词并统计词频
        2. 计算每个词的文档频率（DF）
        3. 计算每个词的逆文档频率（IDF）
        4. 计算平均文档长度（avgdl）
        5. 持久化索引到磁盘

        Args:
            knowledge_base_id: 知识库ID，用于标识索引
            documents: 文档列表，每个文档包含id、content、metadata字段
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
            "df": dict(df),
            "idf": idf,
            "avgdl": avgdl,
            "N": N,
        }
        self._indexes.move_to_end(knowledge_base_id)
        self._evict_if_needed()
        self._persist_index(knowledge_base_id)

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

        检索流程：
        1. 从缓存或磁盘加载索引
        2. 对查询文本进行分词
        3. 遍历所有文档，计算BM25得分
        4. 按得分排序，返回top_k个结果

        得分计算公式：
        score(D, Q) = sum(IDF(qi) * (f(qi,D) * (k1+1)) / (f(qi,D) + k1 * (1-b+b*|D|/avgdl)))

        Args:
            knowledge_base_id: 知识库ID
            query: 查询文本
            top_k: 返回最相关的K个结果，默认5
            filter_metadata: 元数据过滤条件，如 {"document_id": "xxx"} 或 {"document_id": {"$in": ["id1", "id2"]}}

        Returns:
            检索结果列表，每项包含：
            - id: 文档ID
            - content: 文档内容
            - metadata: 文档元数据
            - score: BM25得分
            - source: 来源标识（固定为"bm25"）
        """
        with self._indexes_lock:
            index = self._indexes.get(knowledge_base_id)
            if index is None:
                if self._load_index(knowledge_base_id):
                    index = self._indexes.get(knowledge_base_id)
                if index is None:
                    logger.warning("BM25 index not found for kb_%s, triggering async rebuild", knowledge_base_id)
                    self._async_rebuild_index(knowledge_base_id)
                    return []
            self._indexes.move_to_end(knowledge_base_id)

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
        """
        增量添加文档到BM25索引

        增量更新策略：
        1. 如果文档已存在，先删除旧文档的词频贡献
        2. 添加新文档，更新词频统计
        3. 重新计算IDF和平均文档长度

        相比全量重建，增量更新避免了遍历整个corpus，
        只需要更新受影响的词的DF和IDF。

        Args:
            knowledge_base_id: 知识库ID
            documents: 待添加的文档列表
        """
        index = self._indexes.get(knowledge_base_id)
        if index is None:
            if self._load_index(knowledge_base_id):
                index = self._indexes.get(knowledge_base_id)
            if index is None:
                self.build_index(knowledge_base_id, documents)
                return

        corpus = index["corpus"]
        doc_lengths = index["doc_lengths"]
        doc_contents = index.get("doc_contents", {})
        doc_metadatas = index.get("doc_metadatas", {})
        df = defaultdict(int, index.get("df", {}))

        added_length = 0
        for doc in documents:
            doc_id = doc["id"]
            if doc_id in corpus:
                old_tokens = corpus[doc_id]
                old_seen = set(old_tokens)
                for term in old_seen:
                    df[term] -= 1
                    if df[term] <= 0:
                        del df[term]
                added_length -= doc_lengths[doc_id]

            tokens = self._tokenize(doc.get("content", ""))
            corpus[doc_id] = tokens
            doc_lengths[doc_id] = len(tokens)
            doc_contents[doc_id] = doc.get("content", "")
            doc_metadatas[doc_id] = doc.get("metadata", {})
            added_length += len(tokens)

            seen_terms = set(tokens)
            for term in seen_terms:
                df[term] += 1

        N = len(corpus)
        total_length = sum(doc_lengths.values())
        avgdl = total_length / N if N > 0 else 1

        idf = {}
        for term, freq in df.items():
            if freq > 0:
                idf[term] = math.log((N - freq + 0.5) / (freq + 0.5) + 1)

        index["df"] = dict(df)
        index["idf"] = idf
        index["avgdl"] = avgdl
        index["N"] = N
        index["doc_contents"] = doc_contents
        index["doc_metadatas"] = doc_metadatas
        self._persist_index(knowledge_base_id)

    def delete_documents(self, knowledge_base_id: str, document_ids: List[str]) -> None:
        """
        增量删除文档并重新计算IDF

        删除流程：
        1. 从corpus中移除文档
        2. 更新词的文档频率（DF）
        3. 重新计算IDF和平均文档长度
        4. 如果知识库为空，删除整个索引

        Args:
            knowledge_base_id: 知识库ID
            document_ids: 待删除的文档ID列表
        """
        index = self._indexes.get(knowledge_base_id)
        if index is None:
            if self._load_index(knowledge_base_id):
                index = self._indexes.get(knowledge_base_id)
            if index is None:
                return

        df = defaultdict(int, index.get("df", {}))
        for doc_id in document_ids:
            old_tokens = index["corpus"].pop(doc_id, None)
            if old_tokens is not None:
                old_seen = set(old_tokens)
                for term in old_seen:
                    df[term] -= 1
                    if df[term] <= 0:
                        del df[term]
            index["doc_lengths"].pop(doc_id, None)
            index.get("doc_contents", {}).pop(doc_id, None)
            index.get("doc_metadatas", {}).pop(doc_id, None)

        if not index["corpus"]:
            self.delete_index(knowledge_base_id)
            return

        N = len(index["corpus"])
        total_length = sum(index["doc_lengths"].values())
        avgdl = total_length / N if N > 0 else 1

        idf = {}
        for term, freq in df.items():
            if freq > 0:
                idf[term] = math.log((N - freq + 0.5) / (freq + 0.5) + 1)

        index["df"] = dict(df)
        index["idf"] = idf
        index["avgdl"] = avgdl
        index["N"] = N
        self._persist_index(knowledge_base_id)

    def delete_index(self, knowledge_base_id: str) -> None:
        """
        删除整个知识库的BM25索引

        同时删除内存缓存和磁盘持久化文件。

        Args:
            knowledge_base_id: 知识库ID
        """
        with self._indexes_lock:
            self._indexes.pop(knowledge_base_id, None)
        file_path = os.path.join(self._persist_dir, f"bm25_{knowledge_base_id}.json")
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception as e:
                logger.warning("Failed to delete BM25 persist file for kb_%s: %s", knowledge_base_id, str(e))

    def check_index_health(self, knowledge_base_id: str) -> Dict[str, Any]:
        """
        检查BM25索引健康状态

        通过对比数据库ChunkRegistry记录与BM25索引中的文档数量，
        判断索引是否存在数据不一致问题。

        检查维度：
        1. 索引是否存在（内存/磁盘）
        2. BM25索引文档数 vs DB中bm25_indexed=True的分块数
        3. 差异比例是否超过阈值

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            健康检查结果，包含：
            - healthy: 是否健康
            - index_exists: 索引是否存在
            - index_doc_count: BM25索引中的文档数
            - db_chunk_count: DB中已索引的分块数
            - diff_ratio: 差异比例（0~1，0表示完全一致）
            - needs_rebuild: 是否需要重建
        """
        result = {
            "healthy": True,
            "index_exists": False,
            "index_doc_count": 0,
            "db_chunk_count": 0,
            "diff_ratio": 0.0,
            "needs_rebuild": False,
        }

        with self._indexes_lock:
            index = self._indexes.get(knowledge_base_id)
            if index is None:
                if self._load_index(knowledge_base_id):
                    index = self._indexes.get(knowledge_base_id)

        if index is not None:
            result["index_exists"] = True
            result["index_doc_count"] = index.get("N", 0)

        try:
            from app.models.chunk_registry import ChunkRegistry
            db_chunk_count = ChunkRegistry.query.filter_by(
                knowledge_base_id=knowledge_base_id,
                bm25_indexed=True,
                index_status="indexed",
            ).count()
            result["db_chunk_count"] = db_chunk_count
        except Exception as e:
            logger.warning("Failed to query ChunkRegistry for health check kb_%s: %s", knowledge_base_id, str(e))
            return result

        if not result["index_exists"]:
            if db_chunk_count > 0:
                result["healthy"] = False
                result["needs_rebuild"] = True
            return result

        index_count = result["index_doc_count"]
        if db_chunk_count == 0 and index_count == 0:
            return result

        if db_chunk_count == 0 and index_count > 0:
            result["diff_ratio"] = 1.0
            result["healthy"] = False
            result["needs_rebuild"] = True
            return result

        diff = abs(index_count - db_chunk_count)
        result["diff_ratio"] = diff / max(db_chunk_count, 1)

        if result["diff_ratio"] > 0.1:
            result["healthy"] = False
            result["needs_rebuild"] = True

        return result

    def ensure_index(self, knowledge_base_id: str) -> bool:
        """
        确保指定知识库的BM25索引可用

        供外部服务主动调用，在检索前确保索引已就绪。
        如果索引不存在或不健康，触发异步重建。

        适用场景：
        1. 知识库文档处理完成后，主动确保BM25索引可用
        2. 检索服务启动时的预热
        3. 定时健康检查任务

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            索引当前是否可用（True=可用，False=正在重建或无法构建）
        """
        with self._indexes_lock:
            if knowledge_base_id in self._indexes:
                return True

        if self._load_index(knowledge_base_id):
            return True

        health = self.check_index_health(knowledge_base_id)
        if health["needs_rebuild"]:
            logger.info(
                "BM25 index unhealthy for kb_%s (index_exists=%s, index_count=%d, db_count=%d, diff_ratio=%.2f), triggering rebuild",
                knowledge_base_id,
                health["index_exists"],
                health["index_doc_count"],
                health["db_chunk_count"],
                health["diff_ratio"],
            )
            self._async_rebuild_index(knowledge_base_id)
            return False

        if not health["index_exists"] and health["db_chunk_count"] == 0:
            return False

        return health["index_exists"]

    def shutdown(self) -> None:
        """
        关闭BM25索引服务，释放内存缓存

        在应用关闭时调用，清空所有缓存的索引数据。
        """
        with self._indexes_lock:
            count = len(self._indexes)
            self._indexes.clear()
        logger.info("BM25Index shutdown, released %d cached indexes", count)

    def _evict_if_needed(self) -> None:
        """
        当缓存索引数量超过上限时，淘汰最久未访问的索引

        使用LRU（Least Recently Used）淘汰策略：
        - OrderedDict按访问顺序排列，最久未访问的在头部
        - 当索引数量超过_MAX_CACHED_INDEXES（30）时，删除头部的索引
        """
        while len(self._indexes) > self._MAX_CACHED_INDEXES:
            evicted_key, _ = self._indexes.popitem(last=False)
            logger.info("Evicted BM25 index for kb_%s (LRU)", evicted_key)

    def _persist_index(self, knowledge_base_id: str) -> None:
        """
        持久化BM25索引到磁盘

        将内存中的索引数据序列化为JSON格式，保存到data/bm25_index目录。
        使用临时文件+原子替换的方式，避免写入过程中出现数据损坏。

        Args:
            knowledge_base_id: 知识库ID
        """
        index = self._indexes.get(knowledge_base_id)
        if index is None:
            return
        try:
            os.makedirs(self._persist_dir, exist_ok=True)
            file_path = os.path.join(self._persist_dir, f"bm25_{knowledge_base_id}.json")
            tmp_path = file_path + ".tmp"
            serializable = {
                "corpus": {doc_id: tokens for doc_id, tokens in index["corpus"].items()},
                "doc_lengths": index["doc_lengths"],
                "doc_contents": index.get("doc_contents", {}),
                "doc_metadatas": index.get("doc_metadatas", {}),
                "df": index.get("df", {}),
                "idf": index["idf"],
                "avgdl": index["avgdl"],
                "N": index["N"],
            }
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(serializable, f, ensure_ascii=False)
            os.replace(tmp_path, file_path)
        except Exception as e:
            logger.error("Failed to persist BM25 index for kb_%s: %s", knowledge_base_id, str(e))

    def _load_index(self, knowledge_base_id: str) -> bool:
        """
        从磁盘加载BM25索引

        尝试从data/bm25_index目录加载之前持久化的索引文件。
        加载成功后，索引会被添加到内存缓存中。

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            加载成功返回True，否则返回False
        """
        file_path = os.path.join(self._persist_dir, f"bm25_{knowledge_base_id}.json")
        if not os.path.exists(file_path):
            return False
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._indexes[knowledge_base_id] = {
                "corpus": data.get("corpus", {}),
                "doc_lengths": data.get("doc_lengths", {}),
                "doc_contents": data.get("doc_contents", {}),
                "doc_metadatas": data.get("doc_metadatas", {}),
                "df": data.get("df", {}),
                "idf": data.get("idf", {}),
                "avgdl": data.get("avgdl", 1),
                "N": data.get("N", 0),
            }
            logger.info("Loaded BM25 index for kb_%s from disk", knowledge_base_id)
            return True
        except Exception as e:
            logger.error("Failed to load BM25 index for kb_%s: %s", knowledge_base_id, str(e))
            return False

    def _async_rebuild_index(self, knowledge_base_id: str) -> None:
        """
        异步重建BM25索引

        在后台线程中执行索引重建，避免阻塞检索请求。
        使用_rebuilding_kbs集合防止同一知识库的重复重建任务。

        场景：检索时发现索引不存在，触发异步重建，
        当前检索请求返回空结果，后续请求可命中重建后的索引。

        Args:
            knowledge_base_id: 知识库ID
        """
        with self._rebuild_lock:
            if knowledge_base_id in self._rebuilding_kbs:
                logger.debug("BM25 rebuild already in progress for kb_%s, skip", knowledge_base_id)
                return
            self._rebuilding_kbs.add(knowledge_base_id)

        def _do_rebuild():
            try:
                logger.info("Async BM25 rebuild started for kb_%s", knowledge_base_id)
                self._auto_rebuild_from_vector_store(knowledge_base_id)
                logger.info("Async BM25 rebuild completed for kb_%s", knowledge_base_id)
            except Exception as e:
                logger.error("Async BM25 rebuild failed for kb_%s: %s", knowledge_base_id, str(e))
            finally:
                with self._rebuild_lock:
                    self._rebuilding_kbs.discard(knowledge_base_id)

        rebuild_thread = threading.Thread(
            target=_do_rebuild,
            name=f"bm25-rebuild-{knowledge_base_id}",
            daemon=True,
        )
        rebuild_thread.start()

    def _auto_rebuild_from_vector_store(self, knowledge_base_id: str) -> bool:
        """
        从原始文档文件重建BM25索引

        当BM25索引不存在时（服务重启后索引丢失、索引损坏等场景），
        从数据库查找该知识库的文档记录，重新解析原始文件并构建BM25索引。

        为什么不从向量库重建：
        1. 向量库存储的是加密内容，BM25基于关键词匹配需要明文分词
        2. 向量库和BM25索引应保持独立，避免耦合
        3. 原始文档文件包含完整明文，分词效果最佳

        重建流程：
        1. 从数据库查找该知识库的所有已完成文档
        2. 重新解析文档文件，提取明文内容
        3. 分词并构建BM25索引
        4. 持久化索引到磁盘

        Args:
            knowledge_base_id: 知识库ID

        Returns:
            重建成功返回True，否则返回False
        """
        try:
            from app.models.document import Document
            from app.core.document_processor import DocumentProcessor

            documents = Document.query.filter_by(
                knowledge_base_id=knowledge_base_id,
                status="completed",
            ).all()

            if not documents:
                logger.debug("No completed documents in DB for kb_%s, skip BM25 rebuild", knowledge_base_id)
                return False

            processor = DocumentProcessor.get_instance()
            all_chunks = []

            for doc in documents:
                try:
                    parsed = processor.parse_document(doc.file_path, doc.file_type)
                    text = parsed.get("text", "")
                    if not text:
                        continue

                    from app.models.knowledge_base import KnowledgeBase
                    kb = KnowledgeBase.query.get(knowledge_base_id)
                    chunk_kwargs = {
                        "text": text,
                        "strategy": kb.chunk_strategy if kb else "fixed",
                        "chunk_size": kb.chunk_size if kb else 500,
                        "chunk_overlap": kb.chunk_overlap if kb else 50,
                        "metadata": {
                            "document_id": doc.id,
                            "knowledge_base_id": knowledge_base_id,
                            "filename": doc.original_filename,
                        },
                    }
                    if parsed.get("sections"):
                        chunk_kwargs["sections"] = parsed["sections"]

                    chunks = processor.chunk_text(**chunk_kwargs)
                    for i, chunk in enumerate(chunks):
                        all_chunks.append({
                            "id": f"{doc.id}_chunk_{i}",
                            "content": chunk["content"],
                            "metadata": chunk["metadata"],
                        })
                except Exception as doc_err:
                    logger.warning(
                        "Failed to parse doc %s during BM25 rebuild for kb_%s: %s",
                        doc.id, knowledge_base_id, str(doc_err),
                    )
                    continue

            if not all_chunks:
                logger.warning("Auto-rebuild BM25: no chunks extracted for kb_%s", knowledge_base_id)
                return False

            logger.info(
                "Auto-rebuilding BM25 index from original documents: kb_%s, %d chunks from %d docs",
                knowledge_base_id, len(all_chunks), len(documents),
            )
            self.build_index(knowledge_base_id, all_chunks)
            logger.info(
                "Auto-rebuilt BM25 index from original documents: kb_%s, %d chunks, success",
                knowledge_base_id, len(all_chunks),
            )
            return True

        except Exception as e:
            logger.error("Auto-rebuild BM25 index failed for kb_%s: %s", knowledge_base_id, str(e))
            return False

    _CHINESE_STOPWORDS = frozenset({
        "的", "了", "在", "是", "我", "有", "和", "就", "不", "人", "都", "一", "一个",
        "上", "也", "很", "到", "说", "要", "去", "你", "会", "着", "没有", "看", "好",
        "自己", "这", "他", "她", "它", "们", "那", "些", "这个", "那个", "什么", "怎么",
        "如何", "哪", "哪些", "为什么", "吗", "呢", "啊", "吧", "嗯", "哦", "呀", "哈",
        "啦", "呗", "咯", "嘛", "么", "能", "可以", "可", "还", "又", "再", "与", "及",
        "或", "但", "而", "且", "所", "以", "因", "为", "从", "把", "被", "让", "给",
        "对", "等", "之", "其", "此", "些", "该", "每", "各", "某", "任", "何",
        "多", "少", "几", "第", "更", "最", "比", "将", "于", "过", "得", "地",
    })

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        """
        中文分词 - 使用jieba进行精确中文分词，并过滤停用词

        分词策略：
        1. jieba可用时：使用jieba精确模式分词，支持中文词语级匹配
        2. jieba不可用时：回退到字符级正则分词，使用\w+匹配字母数字下划线
        3. 过滤中文停用词，避免"的"、"有"、"哪些"等高频词干扰BM25评分

        jieba分词效果示例：
        - "知识库管理系统" -> ["知识库", "管理", "系统"]
        - "检索增强生成" -> ["检索", "增强", "生成"]
        - "迪士尼有哪些适合儿童玩的" -> ["迪士尼", "适合", "儿童", "玩"]

        Args:
            text: 待分词的文本

        Returns:
            分词后的token列表，已转换为小写，已过滤停用词
        """
        if not text or not text.strip():
            return []

        try:
            import jieba
            tokens = list(jieba.cut(text.strip()))
            filtered = [
                t.strip().lower()
                for t in tokens
                if t.strip() and len(t.strip()) > 0 and t.strip().lower() not in BM25Index._CHINESE_STOPWORDS
            ]
            return filtered
        except ImportError:
            pass

        text_lower = text.lower()
        tokens = re.findall(r"[\w]+", text_lower)
        tokens = [t for t in tokens if t not in BM25Index._CHINESE_STOPWORDS]
        return tokens
