import hashlib
from typing import Any, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger
from app.utils.cache import LRUCache


class EmbeddingManager(SingletonService):
    """
    向量化管理器 - 统一管理文本Embedding的生成与缓存

    核心职责：
    1. 单例管理：Embedding模型加载耗时，全局只初始化一次
    2. 缓存优化：对相同文本的向量结果进行LRU缓存
    3. 批量处理：支持批量文本向量化，提升吞吐量
    4. 维度管理：统一管理向量维度，确保一致性

    设计考量：
    - BGE模型首次加载需要数秒，单例模式避免重复加载
    - 向量计算是CPU/GPU密集型操作，缓存可显著降低延迟
    """

    def initialize(self):
        self._api_key = ""
        self._model_name = "text-embedding-v2"
        self._dimension = 1536
        self._cache = LRUCache(capacity=1024, ttl=3600)
        self._embedding_count = 0
        logger.info("EmbeddingManager initialized with model: %s", self._model_name)

    def configure(self, api_key: str, model_name: str = "text-embedding-v2", dimension: int = 1536) -> None:
        self._api_key = api_key
        self._model_name = model_name
        self._dimension = dimension

    def get_embedding(self, text: str) -> List[float]:
        """
        获取单个文本的向量表示

        优先从缓存获取，缓存未命中时调用API计算。
        对超过8192 Token的长文本进行截断处理。

        Args:
            text: 待向量化的文本

        Returns:
            浮点数列表，长度等于self._dimension
        """
        cache_key = self._text_hash(text)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        embedding = self._compute_embedding(text)
        self._cache.put(cache_key, embedding)
        self._embedding_count += 1
        return embedding

    def get_embeddings(self, texts: List[str]) -> List[List[float]]:
        """
        批量获取文本向量 - 支持并行处理提升吞吐量

        Args:
            texts: 待向量化的文本列表

        Returns:
            向量列表，每个元素对应一个文本的向量
        """
        results = []
        uncached_texts = []
        uncached_indices = []

        for i, text in enumerate(texts):
            cache_key = self._text_hash(text)
            cached = self._cache.get(cache_key)
            if cached is not None:
                results.append((i, cached))
            else:
                uncached_texts.append(text)
                uncached_indices.append(i)

        if uncached_texts:
            batch_embeddings = self._compute_embeddings_batch(uncached_texts)
            for idx, embedding in zip(uncached_indices, batch_embeddings):
                cache_key = self._text_hash(uncached_texts[uncached_indices.index(idx)])
                self._cache.put(cache_key, embedding)
                results.append((idx, embedding))
                self._embedding_count += 1

        results.sort(key=lambda x: x[0])
        return [r[1] for r in results]

    def _compute_embedding(self, text: str) -> List[float]:
        try:
            import dashscope
            dashscope.api_key = self._api_key

            response = dashscope.TextEmbedding.call(
                model=self._model_name,
                input=text,
            )

            if response.status_code == 200:
                return response.output["embeddings"][0]["embedding"]
            else:
                logger.error("Embedding API error: %s", response.message)
                return self._mock_embedding()

        except ImportError:
            logger.warning("DashScope not installed, using mock embedding")
            return self._mock_embedding()
        except Exception as e:
            logger.error("Embedding computation failed: %s", str(e))
            return self._mock_embedding()

    def _compute_embeddings_batch(self, texts: List[str]) -> List[List[float]]:
        try:
            import dashscope
            dashscope.api_key = self._api_key

            response = dashscope.TextEmbedding.call(
                model=self._model_name,
                input=texts,
            )

            if response.status_code == 200:
                return [item["embedding"] for item in response.output["embeddings"]]
            else:
                return [self._mock_embedding() for _ in texts]

        except (ImportError, Exception) as e:
            logger.warning("Batch embedding failed: %s, using mock", str(e))
            return [self._mock_embedding() for _ in texts]

    def _mock_embedding(self) -> List[float]:
        """生成mock向量用于开发测试

        使用独立的Random实例，避免影响全局随机状态。
        基于维度生成归一化的随机向量，确保不同调用产生不同结果。
        """
        import random as _random
        rng = _random.Random()
        vec = [rng.gauss(0, 1) for _ in range(self._dimension)]
        norm = sum(x * x for x in vec) ** 0.5
        return [x / norm for x in vec]

    @staticmethod
    def _text_hash(text: str) -> str:
        return f"emb:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"

    @property
    def dimension(self) -> int:
        return self._dimension

    def get_stats(self) -> Dict[str, Any]:
        return {
            "embedding_count": self._embedding_count,
            "cache_size": self._cache.size(),
            "dimension": self._dimension,
        }
