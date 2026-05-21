"""
向量化管理器模块

本模块负责文本Embedding向量的生成与缓存，是向量检索的基础组件。

支持双模式嵌入引擎：
1. BGE-M3本地模式：使用FlagEmbedding库本地推理，支持Dense+Sparse+ColBERT多粒度
2. DashScope API模式：使用阿里云DashScope API远程调用

模型优先级：
- BGE-M3本地部署优先（延迟低、无API成本、支持多粒度检索）
- DashScope API作为远程备选（无需GPU、按量计费）

核心特性：
- 单例模式：Embedding模型加载耗时，全局只初始化一次
- LRU缓存：对相同文本的向量结果缓存，避免重复计算
- 批量处理：支持批量文本向量化，提升吞吐量
- 自动降级：本地模型不可用时自动切换到API模式

使用示例：
    manager = EmbeddingManager.get_instance()
    embedding = manager.get_embedding("这是一段测试文本")
    print(f"向量维度: {len(embedding)}")
"""

import hashlib
from typing import Any, Dict, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger
from app.utils.cache import LRUCache


class EmbeddingManager(SingletonService):
    """
    向量化管理器 - 统一管理文本Embedding的生成与缓存

    支持双模式嵌入引擎：
    1. BGE-M3本地模式：使用FlagEmbedding库本地推理，支持Dense+Sparse+ColBERT多粒度
    2. DashScope API模式：使用阿里云DashScope API远程调用

    模型优先级：
    - BGE-M3本地部署优先（延迟低、无API成本、支持多粒度检索）
    - DashScope API作为远程备选（无需GPU、按量计费）

    核心职责：
    1. 单例管理：Embedding模型加载耗时，全局只初始化一次
    2. 缓存优化：对相同文本的向量结果进行LRU缓存
    3. 批量处理：支持批量文本向量化，提升吞吐量
    4. 维度管理：统一管理向量维度，确保一致性

    内部状态：
    - _mode: 当前嵌入模式（auto/local/api）
    - _local_model: BGE-M3本地模型实例
    - _cache: LRU缓存，存储文本哈希到向量的映射
    """

    def initialize(self):
        """
        初始化向量化管理器

        初始化内容：
        - _api_key: DashScope API密钥
        - _model_name: 使用的模型名称，默认text-embedding-v3
        - _dimension: 向量维度，默认1024
        - _cache: LRU缓存，容量2048，TTL 1小时
        - _mode: 嵌入模式，auto表示自动选择
        - _local_model: 本地模型实例，延迟加载
        """
        self._api_key = ""
        self._model_name = "text-embedding-v3"
        self._dimension = 1024
        self._cache = LRUCache(capacity=2048, ttl=3600)
        self._embedding_count = 0
        self._mode = "auto"
        self._local_model = None
        self._local_model_name = "BAAI/bge-m3"
        self._local_model_loaded = False
        self._configured_from_app = False
        self._try_configure_from_app()
        logger.info(
            "EmbeddingManager initialized (mode=%s, model=%s, dimension=%d)",
            self._mode, self._model_name, self._dimension,
        )

    def _try_configure_from_app(self) -> None:
        """
        从Flask应用配置中读取Embedding参数，确保环境变量配置生效

        配置项：
        - DASHSCOPE_API_KEY: DashScope API密钥
        - DASHSCOPE_EMBEDDING_MODEL: 嵌入模型名称
        - EMBEDDING_DIMENSION: 向量维度

        如果Flask应用上下文不可用，则使用默认值。
        """
        try:
            from flask import current_app
            api_key = current_app.config.get("DASHSCOPE_API_KEY", "")
            model_name = current_app.config.get("DASHSCOPE_EMBEDDING_MODEL", "text-embedding-v3")
            dimension = current_app.config.get("EMBEDDING_DIMENSION", 1024)

            if api_key:
                self._api_key = api_key
            self._model_name = model_name
            self._dimension = dimension
            self._configured_from_app = True
            logger.info(
                "EmbeddingManager configured from Flask app: model=%s, dimension=%d",
                model_name, dimension,
            )
        except RuntimeError:
            logger.debug("Flask app context not available during EmbeddingManager init")

    def _ensure_configured(self) -> None:
        """
        确保已从Flask配置读取参数，延迟配置到首次使用

        在初始化时Flask应用上下文可能不可用，
        此方法在首次使用嵌入功能时尝试读取配置。
        """
        if self._configured_from_app:
            return
        self._try_configure_from_app()

    def _ensure_local_model(self) -> bool:
        """
        延迟加载BGE-M3本地模型

        首次调用本地嵌入时才加载模型，避免启动时因模型下载卡住。
        模型加载后会缓存在内存中，后续调用直接使用缓存。

        BGE-M3模型特点：
        - 支持多语言（包括中文）
        - 支持Dense、Sparse、ColBERT三种粒度的向量表示
        - 本模块默认使用Dense向量

        Returns:
            模型加载成功返回True，否则返回False
        """
        if self._local_model_loaded:
            return self._local_model is not None

        self._local_model_loaded = True
        try:
            from FlagEmbedding import BGEM3FlagModel
            self._local_model = BGEM3FlagModel(
                self._local_model_name,
                use_fp16=True,
            )
            self._dimension = 1024
            if self._mode == "auto":
                self._mode = "local"
            logger.info("BGE-M3 local model loaded successfully")
            return True
        except ImportError:
            logger.info(
                "FlagEmbedding not installed, local BGE-M3 unavailable. "
                "Install with: pip install FlagEmbedding>=1.2.0"
            )
            if self._mode == "auto":
                self._mode = "api"
            return False
        except Exception as e:
            logger.warning(
                "BGE-M3 local model init failed: %s. "
                "Falling back to DashScope API mode. "
                "If you want local model, ensure FlagEmbedding is installed: "
                "pip install FlagEmbedding>=1.2.0",
                str(e),
            )
            if self._mode == "auto":
                self._mode = "api"
            return False

    def configure(
        self,
        api_key: str = "",
        model_name: str = "text-embedding-v3",
        dimension: int = 1024,
        mode: str = "auto",
    ) -> None:
        """
        配置嵌入管理器

        Args:
            api_key: DashScope API密钥
            model_name: DashScope模型名称，默认text-embedding-v3
            dimension: 向量维度，默认1024
            mode: 嵌入模式
                - auto: 自动选择（优先本地模型）
                - local: 强制使用本地模型
                - api: 强制使用API
        """
        self._api_key = api_key
        self._model_name = model_name
        self._dimension = dimension
        if mode in ("auto", "local", "api"):
            self._mode = mode

    def get_current_model_info(self) -> Dict[str, Any]:
        """
        获取当前实际使用的embedding模型信息

        在mode=auto时，需要确定实际使用的引擎（local或api）。
        此方法用于文档入库时记录模型信息，检索时匹配模型。

        Returns:
            包含model/mode/dimension的字典
        """
        self._ensure_configured()
        actual_mode = self._mode
        if actual_mode == "auto":
            if self._ensure_local_model():
                actual_mode = "local"
            else:
                actual_mode = "api"

        model_name = self._model_name
        if actual_mode == "local":
            model_name = self._local_model_name

        return {
            "embedding_model": model_name,
            "embedding_mode": actual_mode,
            "embedding_dimension": self._dimension,
        }

    def get_embedding_with_mode(self, text: str, mode: str) -> List[float]:
        """
        使用指定模式生成embedding，用于检索时匹配文档入库时的模型

        Args:
            text: 待向量化的文本
            mode: 嵌入模式（local/api）

        Returns:
            浮点数列表
        """
        self._ensure_configured()
        original_mode = self._mode
        try:
            self._mode = mode
            return self._compute_embedding(text)
        finally:
            self._mode = original_mode

    def can_use_mode(self, mode: str) -> bool:
        """
        检查是否能使用指定的嵌入模式

        Args:
            mode: 嵌入模式（local/api）

        Returns:
            True表示可以使用该模式
        """
        self._ensure_configured()
        if mode == "api":
            return bool(self._api_key)
        elif mode == "local":
            return self._ensure_local_model()
        return False

    def get_embedding(self, text: str) -> List[float]:
        """
        获取单个文本的向量表示

        处理流程：
        1. 检查缓存，命中则直接返回
        2. 缓存未命中时，根据模式选择计算方式
        3. 计算结果存入缓存并返回

        Args:
            text: 待向量化的文本

        Returns:
            浮点数列表，长度等于self._dimension
        """
        self._ensure_configured()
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

        处理流程：
        1. 遍历文本列表，检查缓存
        2. 收集未命中的文本，批量计算
        3. 将计算结果存入缓存
        4. 按原始顺序返回结果

        Args:
            texts: 待向量化的文本列表

        Returns:
            向量列表，每个元素对应一个文本的向量
        """
        self._ensure_configured()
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
        """
        根据当前模式计算单个文本的向量

        模式选择逻辑：
        - mode=local: 强制使用本地模型
        - mode=api: 强制使用API
        - mode=auto: 优先尝试本地模型，失败则降级到API

        Args:
            text: 待向量化的文本

        Returns:
            向量列表
        """
        if self._mode in ("local", "auto") and self._ensure_local_model():
            return self._compute_local_embedding(text)
        return self._compute_api_embedding(text)

    def _compute_embeddings_batch(self, texts: List[str]) -> List[List[float]]:
        """
        根据当前模式批量计算文本向量

        Args:
            texts: 待向量化的文本列表

        Returns:
            向量列表
        """
        if self._mode in ("local", "auto") and self._ensure_local_model():
            return self._compute_local_embeddings_batch(texts)
        return self._compute_api_embeddings_batch(texts)

    def _compute_local_embedding(self, text: str) -> List[float]:
        """
        使用BGE-M3本地模型计算向量

        BGE-M3支持三种向量表示：
        - dense_vecs: 稠密向量，适合语义相似度计算
        - sparse_vecs: 稀疏向量，适合关键词匹配
        - colbert_vecs: ColBERT向量，适合细粒度匹配

        本方法只返回稠密向量。

        Args:
            text: 待向量化的文本

        Returns:
            稠密向量列表
        """
        try:
            result = self._local_model.encode(
                [text],
                return_dense=True,
                return_sparse=False,
                return_colbert_vecs=False,
            )
            dense_vecs = result["dense_vecs"]
            return dense_vecs[0].tolist()
        except Exception as e:
            logger.error("BGE-M3 local embedding failed: %s", str(e))
            return self._compute_api_embedding(text)

    def _compute_local_embeddings_batch(self, texts: List[str]) -> List[List[float]]:
        """
        使用BGE-M3本地模型批量计算向量

        批量处理相比单次处理效率更高，因为：
        1. 减少模型推理调用次数
        2. 充分利用GPU并行计算能力

        Args:
            texts: 待向量化的文本列表

        Returns:
            向量列表
        """
        try:
            result = self._local_model.encode(
                texts,
                return_dense=True,
                return_sparse=False,
                return_colbert_vecs=False,
                batch_size=12,
            )
            dense_vecs = result["dense_vecs"]
            return [vec.tolist() for vec in dense_vecs]
        except Exception as e:
            logger.error("BGE-M3 local batch embedding failed: %s", str(e))
            return self._compute_api_embeddings_batch(texts)

    def _compute_api_embedding(self, text: str) -> List[float]:
        """
        使用DashScope API计算向量

        DashScope是阿里云提供的AI服务API，支持多种嵌入模型：
        - text-embedding-v1: 早期版本
        - text-embedding-v2: 改进版本
        - text-embedding-v3: 最新版本，支持多语言

        Args:
            text: 待向量化的文本

        Returns:
            向量列表，API调用失败时返回mock向量
        """
        try:
            import dashscope
            dashscope.api_key = self._api_key

            response = dashscope.TextEmbedding.call(
                model=self._model_name,
                input=text,
            )

            if response.status_code == 200:
                embedding = response.output["embeddings"][0]["embedding"]
                actual_dim = len(embedding)
                if actual_dim != self._dimension:
                    logger.warning(
                        "Embedding dimension mismatch: configured=%d, actual=%d (model=%s). Auto-updating dimension.",
                        self._dimension, actual_dim, self._model_name,
                    )
                    self._dimension = actual_dim
                return embedding
            else:
                logger.error("Embedding API error: %s", response.message)
                return self._mock_embedding()

        except ImportError:
            logger.warning("DashScope not installed, using mock embedding")
            return self._mock_embedding()
        except Exception as e:
            logger.error("Embedding computation failed: %s", str(e))
            return self._mock_embedding()

    def _compute_api_embeddings_batch(self, texts: List[str]) -> List[List[float]]:
        """
        使用DashScope API批量计算向量

        DashScope API支持批量请求，一次请求最多处理25个文本。

        Args:
            texts: 待向量化的文本列表

        Returns:
            向量列表
        """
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
        """
        生成mock向量用于开发测试

        使用独立的Random实例，避免影响全局随机状态。
        基于维度生成归一化的随机向量，确保不同调用产生不同结果。

        Returns:
            归一化的随机向量列表
        """
        import random as _random
        rng = _random.Random()
        vec = [rng.gauss(0, 1) for _ in range(self._dimension)]
        norm = sum(x * x for x in vec) ** 0.5
        return [x / norm for x in vec]

    @staticmethod
    def _text_hash(text: str) -> str:
        """
        计算文本的SHA256哈希，用作缓存Key

        使用SHA256而非MD5的原因：
        1. 更安全，碰撞概率更低
        2. 文本哈希对性能要求不高

        Args:
            text: 输入文本

        Returns:
            带"emb:"前缀的哈希字符串
        """
        return f"emb:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"

    @property
    def dimension(self) -> int:
        """
        当前向量维度

        Returns:
            向量维度整数
        """
        return self._dimension

    @property
    def mode(self) -> str:
        """
        当前嵌入模式

        Returns:
            模式字符串（auto/local/api）
        """
        return self._mode

    def get_stats(self) -> Dict[str, Any]:
        """
        获取EmbeddingManager运行统计信息

        Returns:
            包含以下字段的字典：
            - embedding_count: 累计计算的向量数量
            - cache_size: 缓存条目数
            - dimension: 向量维度
            - mode: 当前模式
            - model_name: 模型名称
            - local_model_available: 本地模型是否可用
        """
        return {
            "embedding_count": self._embedding_count,
            "cache_size": self._cache.size(),
            "dimension": self._dimension,
            "mode": self._mode,
            "model_name": self._model_name,
            "local_model_available": self._local_model is not None,
        }

    def clear_cache(self) -> None:
        """
        清空向量缓存

        在以下场景需要清空缓存：
        1. 切换嵌入模型后
        2. 内存占用过高时
        """
        self._cache.clear()
        logger.info("Embedding cache cleared")

    def shutdown(self) -> None:
        """
        关闭Embedding管理器，释放缓存和模型资源

        在应用关闭时调用，释放GPU内存等资源。
        """
        self._cache.clear()
        self._local_model = None
        logger.info("EmbeddingManager shutdown, cache and model released")

    def embed_batch(self, texts: List[str], max_batch_size: int = 25) -> List[List[float]]:
        """
        批量Embedding接口 - 遵守最大批次大小

        当文本数量超过max_batch_size时，自动分批调用底层接口。
        这是get_embeddings的替代接口，提供更精细的批次控制。

        Args:
            texts: 待向量化的文本列表
            max_batch_size: 每批最大文本数量，默认25

        Returns:
            向量列表
        """
        if not texts:
            return []

        all_embeddings = []
        for i in range(0, len(texts), max_batch_size):
            batch = texts[i:i + max_batch_size]
            batch_result = self._embedding_service.embed_batch(batch)
            all_embeddings.extend(batch_result)

        return all_embeddings
