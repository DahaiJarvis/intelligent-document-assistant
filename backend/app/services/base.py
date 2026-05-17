"""
服务基类模块

本模块提供服务基础设施，包括单例模式、服务容器和服务定位器。

核心组件：
1. SingletonService: 线程安全的单例服务基类
   - 使用RLock实现双重检查锁定模式
   - 防止多线程环境下重复创建实例
   - 防止同一线程因递归调用导致死锁

2. ServiceContainer: 服务容器（工厂模式 + 单例管理）
   - 支持服务注册、延迟加载和单例管理
   - 服务通过名称注册，首次获取时按需创建

3. ServiceLocator: 服务定位器（全局服务访问点）
   - 提供全局静态方法访问服务容器
   - 所有模块通过ServiceLocator获取所需服务
"""

import threading
from typing import Any, Callable, Dict, Optional, Type

from app.utils.logger import logger


class SingletonService:
    """
    线程安全的单例服务基类

    使用RLock（可重入锁）实现双重检查锁定模式，确保多线程环境下
    只创建一个实例，同时避免同一线程因递归/嵌套调用导致的死锁问题。

    关键设计决策：
    1. RLock替代Lock：__init__中调用initialize()可能间接调用get_instance()，
       不可重入锁会导致同一线程永久阻塞
    2. 双重检查锁定：第一次检查无锁快速返回，第二次检查有锁确保线程安全
    3. _singleton_initialized标记：Python的__new__返回已有实例时仍会调用__init__，
       此标记防止初始化逻辑重复执行

    典型死锁场景（使用Lock时）：
        线程A: __new__() → 获取Lock → 创建实例 → __init__() → initialize()
        线程A: initialize() → 调用get_instance() → 尝试获取同一Lock → 死锁!
    """

    _instances: Dict[str, "SingletonService"] = {}
    _lock = threading.RLock()

    def __new__(cls, *args, **kwargs):
        if cls.__name__ not in cls._instances:
            with cls._lock:
                if cls.__name__ not in cls._instances:
                    instance = super().__new__(cls)
                    instance._singleton_initialized = False
                    cls._instances[cls.__name__] = instance
                    logger.debug("Created singleton instance: %s", cls.__name__)
        return cls._instances[cls.__name__]

    def __init__(self, *args, **kwargs):
        if getattr(self, "_singleton_initialized", False):
            return
        self._singleton_initialized = True
        self.initialize()

    def initialize(self) -> None:
        pass

    def shutdown(self) -> None:
        """关闭服务，释放资源。子类可重写此方法执行清理逻辑"""
        pass

    @classmethod
    def get_instance(cls) -> "SingletonService":
        with cls._lock:
            if cls.__name__ not in cls._instances:
                cls._instances[cls.__name__] = cls()
            return cls._instances[cls.__name__]

    @classmethod
    def reset_instance(cls) -> None:
        with cls._lock:
            if cls.__name__ in cls._instances:
                del cls._instances[cls.__name__]
                logger.debug("Reset singleton instance: %s", cls.__name__)


class ServiceContainer:
    """
    服务容器 - 管理服务的注册、创建和生命周期

    采用工厂模式创建服务实例，支持延迟加载和单例管理。
    服务通过名称注册，首次获取时按需创建，后续获取返回同一实例。
    """

    def __init__(self):
        self._services: Dict[str, Any] = {}
        self._factories: Dict[str, Callable] = {}
        self._singletons: Dict[str, Any] = {}
        self._lock = threading.RLock()

    def register(self, name: str, factory: Callable, singleton: bool = True) -> None:
        """
        注册服务到容器

        Args:
            name: 服务名称，用于后续获取
            factory: 服务工厂函数，调用时返回服务实例
            singleton: 是否为单例服务，默认True
        """
        with self._lock:
            self._factories[name] = factory
            if not singleton:
                self._singletons.pop(name, None)
            logger.debug("Registered service: %s (singleton=%s)", name, singleton)

    def get(self, name: str) -> Any:
        """
        获取服务实例

        单例服务首次获取时创建并缓存，后续直接返回缓存实例。
        非单例服务每次获取都创建新实例。

        Args:
            name: 服务名称

        Returns:
            服务实例

        Raises:
            KeyError: 服务未注册
        """
        with self._lock:
            if name in self._singletons:
                return self._singletons[name]

            if name not in self._factories:
                raise KeyError(f"Service '{name}' not registered")

            instance = self._factories[name]()

            if name not in self._singletons:
                self._singletons[name] = instance

            return instance

    def has(self, name: str) -> bool:
        return name in self._factories

    def remove(self, name: str) -> None:
        with self._lock:
            self._factories.pop(name, None)
            self._singletons.pop(name, None)

    def clear(self) -> None:
        with self._lock:
            self._factories.clear()
            self._singletons.clear()


class ServiceLocator:
    """
    服务定位器 - 全局服务访问点

    提供全局静态方法访问服务容器，实现依赖注入的便捷访问。
    所有模块通过ServiceLocator获取所需服务，避免直接依赖具体实现。
    """

    _container: Optional[ServiceContainer] = None

    @classmethod
    def get_container(cls) -> ServiceContainer:
        if cls._container is None:
            cls._container = ServiceContainer()
        return cls._container

    @classmethod
    def get(cls, name: str) -> Any:
        return cls.get_container().get(name)

    @classmethod
    def register(cls, name: str, factory: Callable, singleton: bool = True) -> None:
        cls.get_container().register(name, factory, singleton)

    @classmethod
    def reset(cls) -> None:
        cls._container = None
