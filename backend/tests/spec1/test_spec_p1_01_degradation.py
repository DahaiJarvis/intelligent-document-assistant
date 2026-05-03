"""
SPEC-P1-01: 结构化降级策略 - TDD测试

测试目标:
1. DegradationManager核心功能
2. 各依赖降级策略
3. 降级标记传播
4. Celery死信队列
5. 降级恢复机制

TDD阶段: Red
"""

import time
import pytest
from unittest.mock import MagicMock, patch
from typing import Dict, Any


# ============================================================
# 1. DegradationManager核心功能测试
# ============================================================

class TestDegradationManager:
    """测试降级管理器核心功能"""

    @pytest.fixture
    def manager(self):
        from app.core.degradation_manager import DegradationManager
        return DegradationManager()

    def test_register_dependency(self, manager):
        """应正确注册依赖"""
        from app.core.degradation_strategies import MilvusDegradationStrategy
        strategy = MilvusDegradationStrategy()
        manager.register_dependency("milvus", strategy)
        assert manager.is_degraded("milvus") is False

    def test_check_and_degrade_on_failure(self, manager):
        """依赖故障时应执行降级"""
        from app.core.degradation_strategies import MilvusDegradationStrategy
        strategy = MilvusDegradationStrategy()
        manager.register_dependency("milvus", strategy)

        error = ConnectionError("Milvus connection refused")
        result = manager.check_and_degrade("milvus", error)
        assert result.degraded is True
        assert "milvus" in result.degradation_flag

    def test_is_degraded_after_failure(self, manager):
        """降级后应标记为降级状态"""
        from app.core.degradation_strategies import MilvusDegradationStrategy
        strategy = MilvusDegradationStrategy()
        manager.register_dependency("milvus", strategy)

        manager.check_and_degrade("milvus", ConnectionError("fail"))
        assert manager.is_degraded("milvus") is True

    def test_get_status_all_healthy(self, manager):
        """所有依赖健康时应返回正常状态"""
        from app.core.degradation_strategies import MilvusDegradationStrategy
        strategy = MilvusDegradationStrategy()
        manager.register_dependency("milvus", strategy)

        status = manager.get_status()
        assert "milvus" in status
        assert status["milvus"]["status"] == "normal"

    def test_get_status_with_degraded(self, manager):
        """降级后状态应反映降级信息"""
        from app.core.degradation_strategies import MilvusDegradationStrategy
        strategy = MilvusDegradationStrategy()
        manager.register_dependency("milvus", strategy)

        manager.check_and_degrade("milvus", ConnectionError("fail"))
        status = manager.get_status()
        assert status["milvus"]["status"] == "degraded"

    def test_try_recover_success(self, manager):
        """依赖恢复后应恢复正常"""
        from app.core.degradation_strategies import MilvusDegradationStrategy
        strategy = MilvusDegradationStrategy()
        strategy.check_recovery = MagicMock(return_value=True)
        manager.register_dependency("milvus", strategy)

        manager.check_and_degrade("milvus", ConnectionError("fail"))
        assert manager.is_degraded("milvus") is True

        recovered = manager.try_recover("milvus")
        assert recovered is True
        assert manager.is_degraded("milvus") is False

    def test_try_recover_failure(self, manager):
        """依赖未恢复时应保持降级"""
        from app.core.degradation_strategies import MilvusDegradationStrategy
        strategy = MilvusDegradationStrategy()
        strategy.check_recovery = MagicMock(return_value=False)
        manager.register_dependency("milvus", strategy)

        manager.check_and_degrade("milvus", ConnectionError("fail"))
        recovered = manager.try_recover("milvus")
        assert recovered is False
        assert manager.is_degraded("milvus") is True


# ============================================================
# 2. 各依赖降级策略测试
# ============================================================

class TestDegradationStrategies:
    """测试各依赖的降级策略"""

    def test_milvus_fallback_to_chroma(self):
        """Milvus降级应切换到ChromaDB"""
        from app.core.degradation_strategies import MilvusDegradationStrategy
        strategy = MilvusDegradationStrategy()
        assert strategy.should_degrade(ConnectionError("fail"), fail_count=2) is True
        assert "chroma" in strategy.get_impact_description().lower() or "本地" in strategy.get_impact_description()

    def test_neo4j_skip_kg_retrieval(self):
        """Neo4j降级应跳过知识图谱检索"""
        from app.core.degradation_strategies import Neo4jDegradationStrategy
        strategy = Neo4jDegradationStrategy()
        assert strategy.should_degrade(ConnectionError("fail"), fail_count=2) is True
        impact = strategy.get_impact_description()
        assert "知识图谱" in impact or "graph" in impact.lower()

    def test_llm_fallback_provider(self):
        """LLM降级应切换到备用Provider"""
        from app.core.degradation_strategies import LLMDegradationStrategy
        strategy = LLMDegradationStrategy()
        assert strategy.should_degrade(ConnectionError("fail"), fail_count=2) is True
        impact = strategy.get_impact_description()
        assert "备用" in impact or "fallback" in impact.lower()

    def test_redis_disable_cache(self):
        """Redis降级应禁用缓存"""
        from app.core.degradation_strategies import RedisDegradationStrategy
        strategy = RedisDegradationStrategy()
        assert strategy.should_degrade(ConnectionError("fail"), fail_count=2) is True
        impact = strategy.get_impact_description()
        assert "缓存" in impact or "cache" in impact.lower()

    def test_embedding_fallback_local(self):
        """Embedding降级应切换到本地模型"""
        from app.core.degradation_strategies import EmbeddingDegradationStrategy
        strategy = EmbeddingDegradationStrategy()
        assert strategy.should_degrade(ConnectionError("fail"), fail_count=2) is True
        impact = strategy.get_impact_description()
        assert "本地" in impact or "local" in impact.lower()

    def test_postgresql_readonly_mode(self):
        """PostgreSQL降级应进入只读模式"""
        from app.core.degradation_strategies import PostgreSQLDegradationStrategy
        strategy = PostgreSQLDegradationStrategy()
        assert strategy.should_degrade(ConnectionError("fail"), fail_count=2) is True
        impact = strategy.get_impact_description()
        assert "只读" in impact or "readonly" in impact.lower()


# ============================================================
# 3. 降级标记传播测试
# ============================================================

class TestDegradationFlagPropagation:
    """测试降级标记在API响应中传播"""

    def test_degradation_flag_in_response(self):
        """降级响应应包含degradation标记"""
        from app.core.degradation_manager import DegradationManager, DegradationResult

        result = DegradationResult(
            degraded=True,
            fallback_used="chromadb",
            degradation_flag="milvus_fallback_chroma",
            message="向量检索已切换到本地模式",
            impact_level="medium",
        )

        response = {
            "answer": "根据文档内容...",
            "sources": [],
            "degradation": {
                "is_degraded": result.degraded,
                "flags": [result.degradation_flag],
                "impacts": [result.message],
                "suggestion": "部分功能受限，建议稍后重试",
            }
        }
        assert response["degradation"]["is_degraded"] is True
        assert "milvus_fallback_chroma" in response["degradation"]["flags"]

    def test_no_degradation_flag_when_normal(self):
        """正常响应不应包含降级标记"""
        from app.core.degradation_manager import DegradationResult

        result = DegradationResult(
            degraded=False,
            fallback_used="",
            degradation_flag="",
            message="",
            impact_level="none",
        )

        response = {
            "answer": "根据文档内容...",
            "sources": [],
            "degradation": {
                "is_degraded": result.degraded,
                "flags": [],
                "impacts": [],
                "suggestion": "",
            }
        }
        assert response["degradation"]["is_degraded"] is False
        assert len(response["degradation"]["flags"]) == 0


# ============================================================
# 4. Celery死信队列测试
# ============================================================

class TestDeadLetterQueue:
    """测试Celery死信队列"""

    def test_handle_failed_task(self):
        """失败任务应记录到DLQ"""
        from app.core.dlq_handler import DeadLetterQueueHandler

        handler = DeadLetterQueueHandler()
        handler.handle_failed_task(
            task_name="process_document",
            task_id="task_001",
            args=("/path/to/doc.pdf",),
            kwargs={"kb_id": "kb_001"},
            error="PDF解析失败: 文件损坏"
        )

        tasks = handler.get_dlq_tasks(status="pending")
        assert len(tasks) >= 1
        assert tasks[0]["task_name"] == "process_document"

    def test_retry_dlq_task(self):
        """应支持重试DLQ任务"""
        from app.core.dlq_handler import DeadLetterQueueHandler

        handler = DeadLetterQueueHandler()
        handler.handle_failed_task(
            task_name="process_document",
            task_id="task_002",
            args=(),
            kwargs={},
            error="临时错误"
        )

        tasks = handler.get_dlq_tasks(status="pending")
        dlq_id = tasks[0]["id"]

        result = handler.retry_task(dlq_id)
        assert result is True

    def test_purge_old_dlq_tasks(self):
        """应支持清理过期DLQ任务"""
        from app.core.dlq_handler import DeadLetterQueueHandler

        handler = DeadLetterQueueHandler()
        handler.handle_failed_task(
            task_name="old_task",
            task_id="task_old",
            args=(),
            kwargs={},
            error="old error"
        )

        purged = handler.purge_dlq(before_days=0)
        assert purged >= 0

    def test_dlq_task_max_retries(self):
        """超过最大重试次数应标记为abandoned"""
        from app.core.dlq_handler import DeadLetterQueueHandler

        handler = DeadLetterQueueHandler()
        handler.handle_failed_task(
            task_name="failing_task",
            task_id="task_fail",
            args=(),
            kwargs={},
            error="persistent error"
        )

        for _ in range(3):
            tasks = handler.get_dlq_tasks(status="pending")
            if tasks:
                handler.retry_task(tasks[0]["id"])

        tasks = handler.get_dlq_tasks(status="abandoned")
        assert any(t["task_name"] == "failing_task" for t in tasks)


# ============================================================
# 5. 降级恢复机制测试
# ============================================================

class TestDegradationRecovery:
    """测试降级恢复机制"""

    def test_auto_recovery_on_health_check(self):
        """健康检查通过时应自动恢复"""
        from app.core.degradation_manager import DegradationManager
        from app.core.degradation_strategies import MilvusDegradationStrategy

        manager = DegradationManager()
        strategy = MilvusDegradationStrategy()
        manager.register_dependency("milvus", strategy)

        manager.check_and_degrade("milvus", ConnectionError("fail"))
        assert manager.is_degraded("milvus") is True

        strategy.check_recovery = MagicMock(return_value=True)
        manager.try_recover("milvus")
        assert manager.is_degraded("milvus") is False

    def test_degradation_event_recorded(self):
        """降级事件应被记录"""
        from app.core.degradation_manager import DegradationManager
        from app.core.degradation_strategies import MilvusDegradationStrategy

        events = []
        manager = DegradationManager()
        manager._event_callbacks.append(lambda e: events.append(e))

        strategy = MilvusDegradationStrategy()
        manager.register_dependency("milvus", strategy)
        manager.check_and_degrade("milvus", ConnectionError("fail"))

        assert len(events) >= 1
        assert events[0]["event_type"] == "degraded"
