import random
import time
import threading
from typing import Any, Dict, Generator, List, Optional

from app.services.base import SingletonService
from app.utils.logger import logger


class ModelEndpoint:
    """模型端点 - 表示一个可用的LLM模型实例"""

    def __init__(self, name: str, model_name: str, api_key: str, weight: float = 1.0, priority: int = 0):
        self.name = name
        self.model_name = model_name
        self.api_key = api_key
        self.weight = weight
        self.priority = priority
        self.is_healthy = True
        self.request_count = 0
        self.error_count = 0
        self.last_error_time = 0.0
        self.avg_latency = 0.0
        self._lock = threading.Lock()

    def record_success(self, latency: float) -> None:
        with self._lock:
            self.request_count += 1
            self.avg_latency = (self.avg_latency * (self.request_count - 1) + latency) / self.request_count
            self.is_healthy = True

    def record_error(self) -> None:
        with self._lock:
            self.error_count += 1
            self.last_error_time = time.time()
            if self.error_count >= 3:
                self.is_healthy = False
                logger.warning("Model endpoint %s marked unhealthy after %d errors", self.name, self.error_count)

    def reset_health(self) -> None:
        with self._lock:
            self.error_count = 0
            self.is_healthy = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "model_name": self.model_name,
            "weight": self.weight,
            "priority": self.priority,
            "is_healthy": self.is_healthy,
            "request_count": self.request_count,
            "error_count": self.error_count,
            "avg_latency": round(self.avg_latency, 3),
        }


class ModelLoadBalancer(SingletonService):
    """
    模型负载均衡器 - 多模型支持与智能路由

    支持的负载均衡策略：
    1. weighted_random: 加权随机（默认）
       按权重随机选择模型，适合模型性能差异较大的场景

    2. round_robin: 轮询
       依次选择模型，适合模型性能相近的场景

    3. least_latency: 最低延迟优先
       选择平均延迟最低的模型，适合对响应时间敏感的场景

    4. priority: 优先级
       按优先级选择，高优先级模型不可用时降级到低优先级

    健康检查：
    - 连续3次错误自动标记为不健康
    - 不健康的端点不参与负载均衡
    - 定期重置健康状态（可配置）

    使用场景：
    - 主模型+备用模型的高可用部署
    - 不同规格模型的成本优化
    - 多API Key的轮换使用
    """

    def initialize(self):
        self._endpoints: List[ModelEndpoint] = []
        self._strategy = "weighted_random"
        self._current_index = 0
        self._lock = threading.RLock()
        logger.info("ModelLoadBalancer initialized")

    def configure(
        self,
        endpoints: Optional[List[Dict[str, Any]]] = None,
        strategy: str = "weighted_random",
    ) -> None:
        """
        配置模型端点和负载均衡策略

        Args:
            endpoints: 端点配置列表，每个端点包含name, model_name, api_key, weight, priority
            strategy: 负载均衡策略
        """
        self._strategy = strategy

        if endpoints:
            self._endpoints = []
            for ep_config in endpoints:
                endpoint = ModelEndpoint(
                    name=ep_config.get("name", "default"),
                    model_name=ep_config.get("model_name", "qwen-plus"),
                    api_key=ep_config.get("api_key", ""),
                    weight=ep_config.get("weight", 1.0),
                    priority=ep_config.get("priority", 0),
                )
                self._endpoints.append(endpoint)

        logger.info(
            "ModelLoadBalancer configured: %d endpoints, strategy=%s",
            len(self._endpoints), self._strategy,
        )

    def get_endpoint(self) -> Optional[ModelEndpoint]:
        """
        根据负载均衡策略选择一个可用的模型端点

        Returns:
            选中的ModelEndpoint，无可用端点时返回None
        """
        with self._lock:
            healthy_endpoints = [ep for ep in self._endpoints if ep.is_healthy]

            if not healthy_endpoints:
                logger.warning("No healthy endpoints available, attempting reset")
                for ep in self._endpoints:
                    ep.reset_health()
                healthy_endpoints = self._endpoints

                if not healthy_endpoints:
                    return None

            if self._strategy == "weighted_random":
                return self._weighted_random_select(healthy_endpoints)
            elif self._strategy == "round_robin":
                return self._round_robin_select(healthy_endpoints)
            elif self._strategy == "least_latency":
                return self._least_latency_select(healthy_endpoints)
            elif self._strategy == "priority":
                return self._priority_select(healthy_endpoints)
            else:
                return healthy_endpoints[0]

    @staticmethod
    def _weighted_random_select(endpoints: List[ModelEndpoint]) -> ModelEndpoint:
        total_weight = sum(ep.weight for ep in endpoints)
        r = random.uniform(0, total_weight)
        cumulative = 0.0
        for ep in endpoints:
            cumulative += ep.weight
            if r <= cumulative:
                return ep
        return endpoints[-1]

    def _round_robin_select(self, endpoints: List[ModelEndpoint]) -> ModelEndpoint:
        endpoint = endpoints[self._current_index % len(endpoints)]
        self._current_index += 1
        return endpoint

    @staticmethod
    def _least_latency_select(endpoints: List[ModelEndpoint]) -> ModelEndpoint:
        return min(endpoints, key=lambda ep: ep.avg_latency if ep.request_count > 0 else float("inf"))

    @staticmethod
    def _priority_select(endpoints: List[ModelEndpoint]) -> ModelEndpoint:
        return max(endpoints, key=lambda ep: ep.priority)

    def get_stats(self) -> Dict[str, Any]:
        return {
            "strategy": self._strategy,
            "total_endpoints": len(self._endpoints),
            "healthy_endpoints": sum(1 for ep in self._endpoints if ep.is_healthy),
            "endpoints": [ep.to_dict() for ep in self._endpoints],
        }

    def reset_all_health(self) -> None:
        for ep in self._endpoints:
            ep.reset_health()
        logger.info("All model endpoints health reset")
