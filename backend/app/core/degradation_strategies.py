"""
降级策略 - 各依赖的降级策略定义

策略类型：
1. MilvusDegradationStrategy: Milvus -> ChromaDB
2. Neo4jDegradationStrategy: Neo4j -> 跳过知识图谱检索
3. LLMDegradationStrategy: LLM -> 备用Provider
4. RedisDegradationStrategy: Redis -> 禁用缓存
5. EmbeddingDegradationStrategy: API Embedding -> 本地模型
6. PostgreSQLDegradationStrategy: PostgreSQL -> 只读模式
"""

import time
from typing import Any, Dict

from app.utils.logger import logger


class DegradationStrategy:
    """降级策略基类"""

    RECOVERY_CHECK_INTERVAL = 30

    def __init__(self):
        self._last_recovery_check: float = 0

    def should_degrade(self, error: Exception, fail_count: int = 1) -> bool:
        """判断是否应降级"""
        return fail_count >= 2

    def get_impact_description(self) -> str:
        """获取降级影响描述"""
        return "服务降级"

    def check_recovery(self) -> bool:
        """检查依赖是否已恢复"""
        return False

    def _should_check_recovery(self) -> bool:
        """是否到了检查恢复的时间"""
        now = time.time()
        if now - self._last_recovery_check >= self.RECOVERY_CHECK_INTERVAL:
            self._last_recovery_check = now
            return True
        return False


class MilvusDegradationStrategy(DegradationStrategy):
    """Milvus降级策略 - 切换到ChromaDB"""

    def should_degrade(self, error: Exception, fail_count: int = 1) -> bool:
        return fail_count >= 2 or isinstance(error, ConnectionError)

    def get_impact_description(self) -> str:
        return "向量检索已切换到本地ChromaDB模式，检索性能可能下降"

    def check_recovery(self) -> bool:
        if not self._should_check_recovery():
            return False

        try:
            from pymilvus import connections, utility
            from app.utils.helpers import safe_get_env

            host = safe_get_env("MILVUS_HOST", "localhost")
            port = safe_get_env("MILVUS_PORT", "19530")

            connections.connect(
                alias="recovery_check",
                host=host,
                port=port,
                timeout=5,
            )
            is_connected = utility.get_connection_addr("recovery_check") is not None
            try:
                connections.disconnect("recovery_check")
            except Exception as e:
                logger.debug("Milvus disconnect cleanup failed: %s", str(e))

            if is_connected:
                logger.info("Milvus recovery check: service restored")
            return is_connected
        except Exception as e:
            logger.debug("Milvus recovery check failed: %s", str(e))
            return False


class Neo4jDegradationStrategy(DegradationStrategy):
    """Neo4j降级策略 - 跳过知识图谱检索"""

    def should_degrade(self, error: Exception, fail_count: int = 1) -> bool:
        return fail_count >= 2 or isinstance(error, ConnectionError)

    def get_impact_description(self) -> str:
        return "知识图谱检索已禁用，实体关系查询不可用"

    def check_recovery(self) -> bool:
        if not self._should_check_recovery():
            return False

        try:
            from neo4j import GraphDatabase
            from app.utils.helpers import safe_get_env

            uri = safe_get_env("NEO4J_URI", "bolt://localhost:7687")
            user = safe_get_env("NEO4J_USER", "neo4j")
            password = safe_get_env("NEO4J_PASSWORD", "")

            driver = GraphDatabase.driver(uri, auth=(user, password), connection_timeout=5)
            with driver.session() as session:
                session.run("RETURN 1")
            driver.close()

            logger.info("Neo4j recovery check: service restored")
            return True
        except Exception as e:
            logger.debug("Neo4j recovery check failed: %s", str(e))
            return False


class LLMDegradationStrategy(DegradationStrategy):
    """LLM降级策略 - 切换到备用Provider"""

    def should_degrade(self, error: Exception, fail_count: int = 1) -> bool:
        return fail_count >= 2 or isinstance(error, ConnectionError)

    def get_impact_description(self) -> str:
        return "LLM已切换到备用Provider，响应质量可能下降"

    def check_recovery(self) -> bool:
        if not self._should_check_recovery():
            return False

        try:
            from app.core.llm_client import LLMClient

            client = LLMClient.get_instance()
            if client and client._provider:
                test_messages = [{"role": "user", "content": "ping"}]
                result = client._provider.chat(
                    messages=test_messages,
                    temperature=0.1,
                    max_tokens=5,
                )
                if result and result.get("content"):
                    logger.info("LLM recovery check: primary provider restored")
                    return True
            return False
        except Exception as e:
            logger.debug("LLM recovery check failed: %s", str(e))
            return False


class RedisDegradationStrategy(DegradationStrategy):
    """Redis降级策略 - 禁用缓存"""

    def should_degrade(self, error: Exception, fail_count: int = 1) -> bool:
        return fail_count >= 2 or isinstance(error, ConnectionError)

    def get_impact_description(self) -> str:
        return "缓存已禁用，请求可能变慢"

    def check_recovery(self) -> bool:
        if not self._should_check_recovery():
            return False

        try:
            import redis as redis_lib
            from app.utils.helpers import safe_get_env

            host = safe_get_env("REDIS_HOST", "localhost")
            port = int(safe_get_env("REDIS_PORT", "6379"))
            password = safe_get_env("REDIS_PASSWORD", "")
            db = int(safe_get_env("REDIS_DB", "0"))

            client = redis_lib.Redis(
                host=host, port=port, password=password or None,
                db=db, socket_timeout=5, socket_connect_timeout=5,
            )
            client.ping()
            client.close()

            logger.info("Redis recovery check: service restored")
            return True
        except Exception as e:
            logger.debug("Redis recovery check failed: %s", str(e))
            return False


class EmbeddingDegradationStrategy(DegradationStrategy):
    """Embedding降级策略 - 切换到本地模型"""

    def should_degrade(self, error: Exception, fail_count: int = 1) -> bool:
        return fail_count >= 2 or isinstance(error, ConnectionError)

    def get_impact_description(self) -> str:
        return "Embedding已切换到本地模型，向量质量可能下降"

    def check_recovery(self) -> bool:
        if not self._should_check_recovery():
            return False

        try:
            import requests
            from app.utils.helpers import safe_get_env

            api_base = safe_get_env("EMBEDDING_API_BASE", "")
            api_key = safe_get_env("EMBEDDING_API_KEY", "")

            if not api_base:
                return False

            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"

            response = requests.post(
                f"{api_base}/embeddings",
                json={"input": "test", "model": "text-embedding-v1"},
                headers=headers,
                timeout=10,
            )

            if response.status_code == 200:
                logger.info("Embedding API recovery check: service restored")
                return True
            return False
        except Exception as e:
            logger.debug("Embedding API recovery check failed: %s", str(e))
            return False


class PostgreSQLDegradationStrategy(DegradationStrategy):
    """PostgreSQL降级策略 - 只读模式"""

    def should_degrade(self, error: Exception, fail_count: int = 1) -> bool:
        return fail_count >= 2 or isinstance(error, ConnectionError)

    def get_impact_description(self) -> str:
        return "数据库已进入只读模式，写入操作不可用"

    def check_recovery(self) -> bool:
        if not self._should_check_recovery():
            return False

        try:
            from app.extensions import db

            result = db.session.execute(db.text("SELECT 1")).scalar()
            if result == 1:
                try:
                    db.session.execute(db.text("SELECT pg_is_in_recovery()")).scalar()
                    logger.info("PostgreSQL recovery check: service restored")
                    return True
                except Exception as e:
                    logger.debug("PostgreSQL recovery check query failed (writable): %s", str(e))
                    logger.info("PostgreSQL recovery check: writable, service restored")
                    return True
            return False
        except Exception as e:
            logger.debug("PostgreSQL recovery check failed: %s", str(e))
            return False
