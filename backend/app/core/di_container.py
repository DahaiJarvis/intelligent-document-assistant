"""
DI容器 - 依赖注入容器

功能：
1. 服务注册（接口-实现/工厂函数）
2. 生命周期管理（Singleton/Transient/Scoped）
3. 自动依赖解析
4. 循环依赖检测
"""

import inspect
import threading
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Type, TypeVar

from app.utils.logger import logger

T = TypeVar("T")


class ServiceLifetime(Enum):
    """服务生命周期"""
    SINGLETON = "singleton"
    TRANSIENT = "transient"
    SCOPED = "scoped"


class _ServiceRegistration:
    """服务注册信息"""

    def __init__(
        self,
        interface_type: type,
        implementation_type: type,
        factory: Optional[Callable] = None,
        lifetime: ServiceLifetime = ServiceLifetime.TRANSIENT,
    ):
        self.interface_type = interface_type
        self.implementation_type = implementation_type
        self.factory = factory
        self.lifetime = lifetime
        self.singleton_instance: Optional[Any] = None


class _Scope:
    """作用域"""

    def __init__(self, container: "DIContainer"):
        self._container = container
        self._scoped_instances: Dict[type, Any] = {}

    def resolve(self, interface_type: Type[T]) -> T:
        """在作用域内解析服务"""
        registration = self._container._get_registration(interface_type)

        if registration.lifetime == ServiceLifetime.SCOPED:
            if interface_type in self._scoped_instances:
                return self._scoped_instances[interface_type]

            instance = self._container._create_instance(registration, self)
            self._scoped_instances[interface_type] = instance
            return instance

        return self._container.resolve(interface_type)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._scoped_instances.clear()


class DIContainer:
    """DI容器"""

    _RESOLVING_SENTINEL = object()

    def __init__(self):
        self._registrations: Dict[type, _ServiceRegistration] = {}
        self._lock = threading.Lock()
        self._resolving: set = set()

    def register(
        self,
        interface_type: type,
        implementation_type: type,
        lifetime: ServiceLifetime = ServiceLifetime.TRANSIENT,
    ) -> None:
        """注册服务"""
        self._registrations[interface_type] = _ServiceRegistration(
            interface_type=interface_type,
            implementation_type=implementation_type,
            lifetime=lifetime,
        )

    def register_factory(
        self,
        interface_type: type,
        factory: Callable,
        lifetime: ServiceLifetime = ServiceLifetime.TRANSIENT,
    ) -> None:
        """使用工厂函数注册服务"""
        self._registrations[interface_type] = _ServiceRegistration(
            interface_type=interface_type,
            implementation_type=interface_type,
            factory=factory,
            lifetime=lifetime,
        )

    def resolve(self, interface_type: Type[T]) -> T:
        """解析服务"""
        registration = self._get_registration(interface_type)

        if registration.lifetime == ServiceLifetime.SINGLETON:
            if registration.singleton_instance is not None:
                return registration.singleton_instance

            with self._lock:
                if registration.singleton_instance is not None:
                    return registration.singleton_instance

                instance = self._create_instance(registration)
                registration.singleton_instance = instance
                return instance

        return self._create_instance(registration)

    def is_registered(self, interface_type: type) -> bool:
        """检查服务是否已注册"""
        return interface_type in self._registrations

    def create_scope(self) -> _Scope:
        """创建作用域"""
        return _Scope(self)

    def _get_registration(self, interface_type: type) -> _ServiceRegistration:
        """获取服务注册信息"""
        if interface_type not in self._registrations:
            raise ValueError(f"Service not registered: {interface_type.__name__}")
        return self._registrations[interface_type]

    def _create_instance(
        self,
        registration: _ServiceRegistration,
        scope: Optional[_Scope] = None,
    ) -> Any:
        """创建服务实例"""
        if registration.factory:
            return registration.factory()

        impl_type = registration.implementation_type

        if impl_type in self._resolving:
            raise ValueError(f"circular dependency detected for {impl_type.__name__}")

        self._resolving.add(impl_type)
        try:
            try:
                return impl_type()
            except TypeError:
                pass

            try:
                constructor = impl_type.__init__
                sig = inspect.signature(constructor)
                params = list(sig.parameters.values())

                if len(params) <= 1:
                    return impl_type()

                kwargs = {}
                for param in params[1:]:
                    if param.annotation == inspect.Parameter.empty:
                        continue

                    param_type = param.annotation
                    if param_type in self._registrations:
                        if scope and self._registrations[param_type].lifetime == ServiceLifetime.SCOPED:
                            kwargs[param.name] = scope.resolve(param_type)
                        else:
                            kwargs[param.name] = self.resolve(param_type)
                    elif param.default != inspect.Parameter.empty:
                        continue
                    else:
                        raise ValueError(
                            f"Missing dependency: {param_type.__name__} for {impl_type.__name__}"
                        )

                return impl_type(**kwargs)

            except ValueError:
                raise
            except Exception as e:
                if "circular" in str(e).lower() or "循环" in str(e):
                    raise
                raise ValueError(f"circular dependency detected for {impl_type.__name__}") from e
        finally:
            self._resolving.discard(impl_type)
