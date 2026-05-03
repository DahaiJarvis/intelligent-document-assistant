"""
SPEC-P2-01: DI改造与异步化 - TDD测试

测试目标:
1. DI容器核心功能
2. 服务注册与解析
3. 生命周期管理（Singleton/Transient/Scoped）
4. 异步服务基类
5. 异步任务编排
6. 配置注入

TDD阶段: Red
"""

import asyncio
import pytest
from unittest.mock import MagicMock, patch
from typing import Dict, Any


# ============================================================
# 1. DI容器核心功能测试
# ============================================================

class TestDIContainer:
    """测试DI容器核心功能"""

    def test_register_and_resolve(self):
        """应注册并解析服务"""
        from app.core.di_container import DIContainer

        container = DIContainer()

        class MockService:
            def __init__(self):
                self.name = "mock"

        container.register(MockService, MockService)
        instance = container.resolve(MockService)
        assert instance is not None
        assert instance.name == "mock"

    def test_register_with_interface(self):
        """应支持接口-实现注册"""
        from app.core.di_container import DIContainer
        from abc import ABC, abstractmethod

        class ILLMService(ABC):
            @abstractmethod
            def chat(self, messages): ...

        class DashScopeLLMService(ILLMService):
            def chat(self, messages):
                return {"content": "response"}

        container = DIContainer()
        container.register(ILLMService, DashScopeLLMService)
        instance = container.resolve(ILLMService)
        assert isinstance(instance, DashScopeLLMService)

    def test_register_with_factory(self):
        """应支持工厂函数注册"""
        from app.core.di_container import DIContainer

        container = DIContainer()

        class ConfigService:
            def __init__(self, env):
                self.env = env

        container.register_factory(
            ConfigService,
            factory=lambda: ConfigService(env="testing")
        )
        instance = container.resolve(ConfigService)
        assert instance.env == "testing"

    def test_resolve_unregistered_raises_error(self):
        """解析未注册服务应抛出错误"""
        from app.core.di_container import DIContainer

        container = DIContainer()

        class UnregisteredService:
            pass

        with pytest.raises(Exception):
            container.resolve(UnregisteredService)

    def test_is_registered(self):
        """应检查服务是否已注册"""
        from app.core.di_container import DIContainer

        container = DIContainer()

        class MyService:
            pass

        assert container.is_registered(MyService) is False
        container.register(MyService, MyService)
        assert container.is_registered(MyService) is True


# ============================================================
# 2. 生命周期管理测试
# ============================================================

class TestServiceLifetime:
    """测试服务生命周期管理"""

    def test_singleton_lifetime(self):
        """Singleton生命周期应返回同一实例"""
        from app.core.di_container import DIContainer, ServiceLifetime

        container = DIContainer()

        class SingletonService:
            pass

        container.register(SingletonService, SingletonService, lifetime=ServiceLifetime.SINGLETON)
        instance1 = container.resolve(SingletonService)
        instance2 = container.resolve(SingletonService)
        assert instance1 is instance2

    def test_transient_lifetime(self):
        """Transient生命周期应返回新实例"""
        from app.core.di_container import DIContainer, ServiceLifetime

        container = DIContainer()

        class TransientService:
            pass

        container.register(TransientService, TransientService, lifetime=ServiceLifetime.TRANSIENT)
        instance1 = container.resolve(TransientService)
        instance2 = container.resolve(TransientService)
        assert instance1 is not instance2

    def test_scoped_lifetime_within_scope(self):
        """Scoped生命周期在同一Scope内应返回同一实例"""
        from app.core.di_container import DIContainer, ServiceLifetime

        container = DIContainer()

        class ScopedService:
            pass

        container.register(ScopedService, ScopedService, lifetime=ServiceLifetime.SCOPED)

        with container.create_scope() as scope:
            instance1 = scope.resolve(ScopedService)
            instance2 = scope.resolve(ScopedService)
            assert instance1 is instance2

    def test_scoped_lifetime_across_scopes(self):
        """Scoped生命周期在不同Scope应返回不同实例"""
        from app.core.di_container import DIContainer, ServiceLifetime

        container = DIContainer()

        class ScopedService:
            pass

        container.register(ScopedService, ScopedService, lifetime=ServiceLifetime.SCOPED)

        with container.create_scope() as scope1:
            instance1 = scope1.resolve(ScopedService)

        with container.create_scope() as scope2:
            instance2 = scope2.resolve(ScopedService)

        assert instance1 is not instance2

    def test_default_lifetime_is_transient(self):
        """默认生命周期应为Transient"""
        from app.core.di_container import DIContainer, ServiceLifetime

        container = DIContainer()

        class DefaultService:
            pass

        container.register(DefaultService, DefaultService)
        instance1 = container.resolve(DefaultService)
        instance2 = container.resolve(DefaultService)
        assert instance1 is not instance2


# ============================================================
# 3. 依赖注入链测试
# ============================================================

class TestDependencyChain:
    """测试依赖注入链"""

    def test_resolve_with_dependencies(self):
        """应自动解析构造函数依赖"""
        from app.core.di_container import DIContainer

        container = DIContainer()

        class ConfigService:
            def __init__(self):
                self.db_url = "sqlite:///test.db"

        class RepositoryService:
            def __init__(self, config: ConfigService):
                self.config = config

        container.register(ConfigService, ConfigService)
        container.register(RepositoryService, RepositoryService)

        repo = container.resolve(RepositoryService)
        assert repo.config is not None
        assert repo.config.db_url == "sqlite:///test.db"

    def test_circular_dependency_detection(self):
        """应检测循环依赖"""
        from app.core.di_container import DIContainer

        container = DIContainer()

        class ServiceA:
            def __init__(self, b: 'ServiceB'):
                self.b = b

        class ServiceB:
            def __init__(self, a: ServiceA):
                self.a = a

        container.register(ServiceA, ServiceA)
        container.register(ServiceB, ServiceB)

        with pytest.raises(Exception, match="circular|循环"):
            container.resolve(ServiceA)


# ============================================================
# 4. 异步服务基类测试
# ============================================================

class TestAsyncServiceBase:
    """测试异步服务基类"""

    def test_async_service_initialization(self):
        """异步服务应正确初始化"""
        from app.core.async_service_base import AsyncServiceBase

        class MyAsyncService(AsyncServiceBase):
            async def _initialize(self):
                self._initialized = True

            async def _shutdown(self):
                self._shutdown = True

        service = MyAsyncService()
        assert service._initialized is False

    @pytest.mark.asyncio
    async def test_async_service_start(self):
        """异步服务应支持启动"""
        from app.core.async_service_base import AsyncServiceBase

        class MyAsyncService(AsyncServiceBase):
            async def _initialize(self):
                self._initialized = True

            async def _shutdown(self):
                pass

        service = MyAsyncService()
        await service.start()
        assert service._initialized is True

    @pytest.mark.asyncio
    async def test_async_service_stop(self):
        """异步服务应支持停止"""
        from app.core.async_service_base import AsyncServiceBase

        class MyAsyncService(AsyncServiceBase):
            async def _initialize(self):
                pass

            async def _shutdown(self):
                self._shutdown_flag = True

        service = MyAsyncService()
        await service.start()
        await service.stop()
        assert service._shutdown_flag is True

    @pytest.mark.asyncio
    async def test_async_service_health_check(self):
        """异步服务应支持健康检查"""
        from app.core.async_service_base import AsyncServiceBase

        class MyAsyncService(AsyncServiceBase):
            async def _initialize(self):
                pass

            async def _shutdown(self):
                pass

            async def _health_check(self):
                return {"status": "healthy"}

        service = MyAsyncService()
        await service.start()
        health = await service.health_check()
        assert health["status"] == "healthy"


# ============================================================
# 5. 异步任务编排测试
# ============================================================

class TestAsyncTaskOrchestrator:
    """测试异步任务编排"""

    @pytest.mark.asyncio
    async def test_run_parallel_tasks(self):
        """应并行执行任务"""
        from app.core.async_task_orchestrator import AsyncTaskOrchestrator

        orchestrator = AsyncTaskOrchestrator()

        results = []

        async def task1():
            results.append("task1")
            return "result1"

        async def task2():
            results.append("task2")
            return "result2"

        outputs = await orchestrator.run_parallel([task1, task2])
        assert len(outputs) == 2
        assert "task1" in results
        assert "task2" in results

    @pytest.mark.asyncio
    async def test_run_sequential_tasks(self):
        """应顺序执行任务"""
        from app.core.async_task_orchestrator import AsyncTaskOrchestrator

        orchestrator = AsyncTaskOrchestrator()

        execution_order = []

        async def task1():
            execution_order.append(1)
            return "result1"

        async def task2():
            execution_order.append(2)
            return "result2"

        outputs = await orchestrator.run_sequential([task1, task2])
        assert execution_order == [1, 2]

    @pytest.mark.asyncio
    async def test_parallel_with_max_concurrency(self):
        """并行执行应限制最大并发数"""
        from app.core.async_task_orchestrator import AsyncTaskOrchestrator

        orchestrator = AsyncTaskOrchestrator(max_concurrency=2)

        active_count = 0
        max_active = 0

        async def task():
            nonlocal active_count, max_active
            active_count += 1
            max_active = max(max_active, active_count)
            await asyncio.sleep(0.05)
            active_count -= 1
            return "done"

        tasks = [task for _ in range(5)]
        await orchestrator.run_parallel(tasks)
        assert max_active <= 2

    @pytest.mark.asyncio
    async def test_task_failure_handling(self):
        """任务失败应正确处理"""
        from app.core.async_task_orchestrator import AsyncTaskOrchestrator

        orchestrator = AsyncTaskOrchestrator()

        async def failing_task():
            raise ValueError("task failed")

        async def success_task():
            return "success"

        results = await orchestrator.run_parallel(
            [failing_task, success_task],
            fail_fast=False
        )
        assert len(results) == 2
        assert isinstance(results[0], Exception)
        assert results[1] == "success"

    @pytest.mark.asyncio
    async def test_task_timeout(self):
        """任务超时应正确处理"""
        from app.core.async_task_orchestrator import AsyncTaskOrchestrator

        orchestrator = AsyncTaskOrchestrator()

        async def slow_task():
            await asyncio.sleep(10)
            return "too late"

        with pytest.raises(asyncio.TimeoutError):
            await orchestrator.run_with_timeout(slow_task(), timeout=0.1)


# ============================================================
# 6. 配置注入测试
# ============================================================

class TestConfigInjection:
    """测试配置注入"""

    def test_inject_config_into_service(self):
        """应将配置注入到服务"""
        from app.core.di_container import DIContainer

        container = DIContainer()

        config = {
            "llm": {"provider": "dashscope", "model": "qwen-plus"},
            "vector_db": {"type": "milvus"},
        }

        class LLMService:
            def __init__(self, provider: str, model: str):
                self.provider = provider
                self.model = model

        container.register_factory(
            LLMService,
            factory=lambda: LLMService(
                provider=config["llm"]["provider"],
                model=config["llm"]["model"],
            )
        )

        service = container.resolve(LLMService)
        assert service.provider == "dashscope"
        assert service.model == "qwen-plus"

    def test_config_from_environment(self):
        """应支持从环境变量注入配置"""
        from app.core.config_injection import ConfigInjector

        injector = ConfigInjector()

        with patch.dict("os.environ", {"LLM_PROVIDER": "openai", "LLM_MODEL": "gpt-4"}):
            config = injector.load_from_env(prefix="LLM_")
            assert config["PROVIDER"] == "openai"
            assert config["MODEL"] == "gpt-4"

    def test_config_override_priority(self):
        """配置覆盖优先级: 环境变量 > 配置文件 > 默认值"""
        from app.core.config_injection import ConfigInjector

        injector = ConfigInjector()

        defaults = {"provider": "dashscope", "model": "qwen-turbo"}
        file_config = {"model": "qwen-plus"}

        with patch.dict("os.environ", {"LLM_MODEL": "qwen-max"}):
            merged = injector.merge_configs(
                defaults=defaults,
                file_config=file_config,
                env_prefix="LLM_"
            )
            assert merged["provider"] == "dashscope"
            assert merged["model"] == "qwen-max"
