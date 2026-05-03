"""
异步任务编排器 - 编排多步骤异步任务

功能：
1. 并行执行任务（支持最大并发数限制）
2. 顺序执行任务
3. 超时控制
4. 失败处理
5. DAG步骤编排
"""

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from app.utils.logger import logger


@dataclass
class TaskStep:
    """任务步骤"""
    name: str
    handler: Callable
    depends_on: List[str] = field(default_factory=list)
    timeout: float = 30.0
    retry_count: int = 0
    max_retries: int = 0


@dataclass
class StepResult:
    """步骤执行结果"""
    name: str
    status: str = "pending"
    result: Any = None
    error: Optional[str] = None
    duration_ms: float = 0


class AsyncTaskOrchestrator:
    """异步任务编排器"""

    def __init__(self, max_concurrency: int = 10):
        self._max_concurrency = max_concurrency
        self._steps: Dict[str, TaskStep] = {}
        self._results: Dict[str, StepResult] = {}

    def add_step(
        self,
        name: str,
        handler: Callable,
        depends_on: Optional[List[str]] = None,
        timeout: float = 30.0,
        max_retries: int = 0,
    ) -> None:
        """添加任务步骤"""
        self._steps[name] = TaskStep(
            name=name,
            handler=handler,
            depends_on=depends_on or [],
            timeout=timeout,
            max_retries=max_retries,
        )
        self._results[name] = StepResult(name=name)

    async def execute(self) -> Dict[str, StepResult]:
        """执行所有步骤（DAG模式）"""
        executed: set = set()

        while len(executed) < len(self._steps):
            ready = self._get_ready_steps(executed)

            if not ready:
                remaining = set(self._steps.keys()) - executed
                if remaining:
                    for name in remaining:
                        self._results[name].status = "failed"
                        self._results[name].error = "Unresolved dependencies"
                break

            tasks = []
            for step in ready:
                tasks.append(self._execute_step(step))
                executed.add(step.name)

            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

        return dict(self._results)

    async def run_parallel(
        self,
        tasks: List[Callable],
        fail_fast: bool = True,
    ) -> List[Any]:
        """并行执行任务列表"""
        semaphore = asyncio.Semaphore(self._max_concurrency)

        async def _run_with_semaphore(task):
            async with semaphore:
                if asyncio.iscoroutinefunction(task):
                    return await task()
                else:
                    return await asyncio.get_event_loop().run_in_executor(None, task)

        if fail_fast:
            results = await asyncio.gather(
                *[_run_with_semaphore(t) for t in tasks],
                return_exceptions=False,
            )
            return list(results)
        else:
            results = await asyncio.gather(
                *[_run_with_semaphore(t) for t in tasks],
                return_exceptions=True,
            )
            return list(results)

    async def run_sequential(self, tasks: List[Callable]) -> List[Any]:
        """顺序执行任务列表"""
        results = []
        for task in tasks:
            if asyncio.iscoroutinefunction(task):
                result = await task()
            else:
                result = await asyncio.get_event_loop().run_in_executor(None, task)
            results.append(result)
        return results

    async def run_with_timeout(self, coro, timeout: float = 30.0) -> Any:
        """带超时执行协程"""
        return await asyncio.wait_for(coro, timeout=timeout)

    def _get_ready_steps(self, executed: set) -> List[TaskStep]:
        """获取可执行的步骤"""
        ready = []
        for name, step in self._steps.items():
            if name in executed:
                continue
            if all(dep in executed for dep in step.depends_on):
                ready.append(step)
        return ready

    async def _execute_step(self, step: TaskStep) -> None:
        """执行单个步骤"""
        start_time = time.time()
        result = self._results[step.name]

        for attempt in range(step.max_retries + 1):
            try:
                if asyncio.iscoroutinefunction(step.handler):
                    ret = await asyncio.wait_for(
                        step.handler(),
                        timeout=step.timeout,
                    )
                else:
                    ret = await asyncio.wait_for(
                        asyncio.get_event_loop().run_in_executor(None, step.handler),
                        timeout=step.timeout,
                    )

                result.status = "completed"
                result.result = ret
                result.duration_ms = (time.time() - start_time) * 1000
                return

            except asyncio.TimeoutError:
                result.error = f"Timeout after {step.timeout}s"
                if attempt < step.max_retries:
                    continue
                result.status = "failed"
                result.duration_ms = (time.time() - start_time) * 1000
                return

            except Exception as e:
                result.error = str(e)
                if attempt < step.max_retries:
                    continue
                result.status = "failed"
                result.duration_ms = (time.time() - start_time) * 1000
                return
