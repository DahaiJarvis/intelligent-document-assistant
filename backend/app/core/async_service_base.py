"""
异步服务基类 - 提供异步服务的标准生命周期管理

功能：
1. start/stop生命周期
2. 健康检查
3. 状态管理
4. 子类可重写_initialize/_shutdown/_health_check
"""

import asyncio
import threading
from enum import Enum
from typing import Any, Dict, Optional

from app.utils.logger import logger


class ServiceState(Enum):
    """服务状态"""
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    ERROR = "error"


class AsyncServiceBase:
    """异步服务基类"""

    def __init__(self, service_name: str = ""):
        self._service_name = service_name or self.__class__.__name__
        self._state = ServiceState.STOPPED
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._initialized: bool = False
        self._shutdown_flag: bool = False

    @property
    def state(self) -> ServiceState:
        return self._state

    @property
    def is_running(self) -> bool:
        return self._state == ServiceState.RUNNING

    async def start(self) -> None:
        """启动服务"""
        if self._state == ServiceState.RUNNING:
            return

        self._state = ServiceState.STARTING
        try:
            await self._initialize()
            self._initialized = True
            self._state = ServiceState.RUNNING
            logger.info("Service started: %s", self._service_name)
        except Exception as e:
            self._state = ServiceState.ERROR
            logger.error("Service start failed: %s - %s", self._service_name, str(e))
            raise

    async def stop(self) -> None:
        """停止服务"""
        if self._state != ServiceState.RUNNING:
            return

        self._state = ServiceState.STOPPING
        try:
            await self._shutdown()
            self._shutdown_flag = True
            self._state = ServiceState.STOPPED
            logger.info("Service stopped: %s", self._service_name)
        except Exception as e:
            self._state = ServiceState.ERROR
            logger.error("Service stop failed: %s - %s", self._service_name, str(e))
            raise

    async def health_check(self) -> Dict[str, Any]:
        """健康检查"""
        custom = await self._health_check()
        if custom:
            return custom
        return {
            "service": self._service_name,
            "state": self._state.value,
            "healthy": self._state == ServiceState.RUNNING,
        }

    async def _initialize(self) -> None:
        """子类重写：初始化逻辑"""
        pass

    async def _shutdown(self) -> None:
        """子类重写：关闭逻辑"""
        pass

    async def _health_check(self) -> Optional[Dict[str, Any]]:
        """子类重写：自定义健康检查"""
        return None
