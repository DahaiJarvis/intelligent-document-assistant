"""
API开放平台引擎 - API密钥管理、调用频率限制、API文档自动生成、调用统计

核心功能：
1. API密钥全生命周期管理（创建/吊销/轮换）
2. 基于令牌桶算法的调用频率限制
3. OpenAPI 3.0规范的API文档自动生成
4. API调用统计与配额扣减
5. API访问日志记录
"""

import time
import threading
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.utils.logger import logger


# API文档定义 - OpenAPI 3.0规范
# 定义开放平台对外暴露的所有API端点元信息，用于自动生成API文档和端点列表
API_SPEC = {
    "openapi": "3.0.3",
    "info": {
        "title": "智能文档助手开放平台API",
        "description": "提供文档解析、知识检索、行业模块处理等能力的RESTful API",
        "version": "2.0.0",
    },
    # API服务器地址，对应后端路由前缀
    "servers": [
        {"url": "/api/v2", "description": "开放平台API"},
    ],
    "paths": {},
    # 安全方案定义，所有端点默认使用API Key认证
    "components": {
        "securitySchemes": {
            "ApiKeyAuth": {
                "type": "apiKey",
                "in": "header",
                "name": "X-API-Key",
            },
        },
    },
}

# API端点定义
# 每个端点包含路径、方法、分类、请求参数和响应定义
# 用于自动生成OpenAPI文档和前端端点列表展示
API_ENDPOINTS = [
    {
        "path": "/documents/parse",
        "method": "POST",
        "summary": "文档解析",
        "description": "解析上传的文档，提取文本、表格、图片等内容",
        "category": "document",
        "request_body": {
            "text": {"type": "string", "description": "文档文本内容", "required": True},
            "doc_type": {"type": "string", "description": "文档类型(pdf/word/excel)", "required": False},
            "options": {"type": "object", "description": "解析选项", "required": False},
        },
        "responses": {
            "200": {"description": "解析成功", "schema": {"type": "object"}},
            "400": {"description": "请求参数错误"},
            "401": {"description": "API密钥无效"},
            "429": {"description": "调用频率超限"},
        },
    },
    {
        "path": "/knowledge/search",
        "method": "POST",
        "summary": "知识检索",
        "description": "在知识库中进行语义检索，返回相关文档片段",
        "category": "knowledge",
        "request_body": {
            "query": {"type": "string", "description": "检索查询", "required": True},
            "kb_ids": {"type": "array", "items": {"type": "string"}, "description": "知识库ID列表", "required": False},
            "top_k": {"type": "integer", "description": "返回结果数量", "required": False},
        },
        "responses": {
            "200": {"description": "检索成功"},
            "401": {"description": "API密钥无效"},
            "429": {"description": "调用频率超限"},
        },
    },
    {
        "path": "/industry/process",
        "method": "POST",
        "summary": "行业模块处理",
        "description": "调用指定行业模块处理文档文本",
        "category": "industry",
        "request_body": {
            "module_name": {"type": "string", "description": "行业模块名称", "required": True},
            "text": {"type": "string", "description": "文档文本", "required": True},
            "options": {"type": "object", "description": "处理选项", "required": False},
        },
        "responses": {
            "200": {"description": "处理成功"},
            "400": {"description": "模块不存在"},
            "401": {"description": "API密钥无效"},
            "429": {"description": "调用频率超限"},
        },
    },
    {
        "path": "/qa/ask",
        "method": "POST",
        "summary": "智能问答",
        "description": "基于知识库的RAG智能问答",
        "category": "qa",
        "request_body": {
            "question": {"type": "string", "description": "问题文本", "required": True},
            "kb_ids": {"type": "array", "items": {"type": "string"}, "description": "知识库ID列表", "required": False},
            "stream": {"type": "boolean", "description": "是否流式返回", "required": False},
        },
        "responses": {
            "200": {"description": "问答成功"},
            "401": {"description": "API密钥无效"},
            "429": {"description": "调用频率超限"},
        },
    },
    {
        "path": "/graph/query",
        "method": "POST",
        "summary": "知识图谱查询",
        "description": "查询知识图谱中的实体和关系",
        "category": "graph",
        "request_body": {
            "entity": {"type": "string", "description": "实体名称", "required": True},
            "depth": {"type": "integer", "description": "查询深度", "required": False},
            "relation_type": {"type": "string", "description": "关系类型过滤", "required": False},
        },
        "responses": {
            "200": {"description": "查询成功"},
            "401": {"description": "API密钥无效"},
            "429": {"description": "调用频率超限"},
        },
    },
]


class TokenBucket:
    """
    令牌桶算法实现 - API调用频率限制

    原理：
    1. 桶中以固定速率添加令牌
    2. 每次API调用消耗一个令牌
    3. 桶满时新令牌被丢弃
    4. 桶空时请求被拒绝

    参数：
    - rate: 令牌添加速率（个/秒）
    - capacity: 桶容量（最大令牌数）
    """

    def __init__(self, rate: float, capacity: int):
        """
        初始化令牌桶
        
        Args:
            rate: 令牌填充速率（个/秒），如rate_limit=100时rate=100/60≈1.67
            capacity: 桶容量（最大令牌数），等于单次时间窗口内允许的最大请求数
        """
        self._rate = rate
        self._capacity = capacity
        self._tokens = float(capacity)
        self._last_refill = time.time()
        self._lock = threading.Lock()

    def consume(self, tokens: int = 1) -> bool:
        """
        消费令牌

        Args:
            tokens: 需要消费的令牌数

        Returns:
            是否消费成功（桶中有足够令牌）
        """
        with self._lock:
            now = time.time()
            elapsed = now - self._last_refill
            self._tokens = min(
                self._capacity,
                self._tokens + elapsed * self._rate,
            )
            self._last_refill = now

            if self._tokens >= tokens:
                self._tokens -= tokens
                return True
            return False

    @property
    def available_tokens(self) -> float:
        """当前可用令牌数"""
        with self._lock:
            now = time.time()
            elapsed = now - self._last_refill
            return min(self._capacity, self._tokens + elapsed * self._rate)


class RateLimiter:
    """
    API调用频率限制器

    管理每个API密钥的令牌桶，支持按密钥设置不同的频率限制。
    每个API密钥对应一个独立的TokenBucket实例，通过key_id进行索引。
    """

    def __init__(self):
        # key_id -> TokenBucket 的映射表
        self._buckets: Dict[str, TokenBucket] = {}
        self._lock = threading.Lock()

    def check_rate_limit(self, key_id: str, rate_limit: int) -> Tuple[bool, Dict[str, Any]]:
        """
        检查API调用频率限制

        如果该密钥尚未创建令牌桶，则自动创建。
        令牌桶的填充速率 = rate_limit / 60（将每分钟限制转换为每秒速率），
        桶容量 = rate_limit（允许瞬间突发到上限）。

        Args:
            key_id: API密钥ID，作为令牌桶的索引键
            rate_limit: 每分钟允许的调用次数

        Returns:
            (是否允许, 限制信息) - 限制信息包含limit/remaining/reset字段
        """
        with self._lock:
            if key_id not in self._buckets:
                rate = rate_limit / 60.0
                self._buckets[key_id] = TokenBucket(rate=rate, capacity=rate_limit)

        bucket = self._buckets[key_id]
        allowed = bucket.consume()

        limit_info = {
            "limit": rate_limit,
            "remaining": int(bucket.available_tokens),
            "reset": int(time.time()) + 60,
        }

        return allowed, limit_info

    def reset(self, key_id: str) -> None:
        """重置指定密钥的频率限制"""
        with self._lock:
            self._buckets.pop(key_id, None)


class APIPlatformManager:
    """
    API开放平台管理器

    核心职责：
    1. API密钥验证
    2. 调用频率限制
    3. API文档生成
    4. 调用统计记录
    5. 配额扣减
    """

    # 模块级共享RateLimiter实例，确保令牌桶状态在请求间持久化
    # 因为APIPlatformManager不是单例，每次请求会创建新实例，
    # 但RateLimiter必须是共享的，否则令牌桶状态会在请求间丢失
    _shared_rate_limiter = RateLimiter()

    def __init__(self):
        self._rate_limiter = self._shared_rate_limiter

    def validate_api_key(self, raw_key: str) -> Optional[Dict[str, Any]]:
        """
        验证API密钥

        验证流程：
        1. 检查密钥格式（必须以ida_开头）
        2. 计算密钥的SHA256哈希，在数据库中查找匹配的活跃密钥
        3. 检查密钥是否过期
        4. 更新密钥的调用次数和最后使用时间

        Args:
            raw_key: 原始API密钥（ida_xxxx格式）

        Returns:
            验证成功返回密钥信息字典，失败返回None
        """
        if not raw_key or not raw_key.startswith("ida_"):
            return None

        try:
            from app.models.platform import APIKey
            key_hash = APIKey.hash_key(raw_key)
            api_key = APIKey.query.filter_by(key_hash=key_hash, status="active").first()
            if not api_key:
                return None

            if api_key.expires_at and datetime.now(timezone.utc) > api_key.expires_at.replace(tzinfo=timezone.utc):
                return None

            api_key.total_calls += 1
            api_key.last_used_at = datetime.now(timezone.utc)
            from app.extensions import db
            db.session.commit()

            return api_key.to_dict()
        except Exception as e:
            logger.error("API key validation failed: %s", str(e))
            return None

    def check_rate_limit(self, key_id: str, rate_limit: int) -> Tuple[bool, Dict[str, Any]]:
        """
        检查API调用频率限制

        Args:
            key_id: API密钥ID
            rate_limit: 每分钟允许的调用次数

        Returns:
            (是否允许, 限制信息)
        """
        return self._rate_limiter.check_rate_limit(key_id, rate_limit)

    def check_quota(self, tenant_id: str, quota_type: str) -> bool:
        """
        检查租户配额是否充足

        Args:
            tenant_id: 租户ID
            quota_type: 配额类型

        Returns:
            是否有足够配额（异常时拒绝请求，采用fail-closed策略）
        """
        try:
            from app.models.platform import TenantQuota
            quota = TenantQuota.query.filter_by(
                tenant_id=tenant_id,
                quota_type=quota_type,
            ).first()
            if not quota:
                return True
            return not quota.is_exceeded
        except Exception as e:
            logger.error("Quota check failed: %s", str(e))
            return False

    def consume_quota(self, tenant_id: str, quota_type: str, amount: int = 1) -> bool:
        """
        消耗租户配额

        在API调用成功后扣减租户的配额使用量。
        如果配额记录不存在（如企业版无限配额），则直接返回True。

        Args:
            tenant_id: 租户ID
            quota_type: 配额类型（api_calls/documents/storage等）
            amount: 消耗数量，默认为1

        Returns:
            是否消耗成功（配额未超限时返回True）
        """
        try:
            from app.models.platform import TenantQuota
            quota = TenantQuota.query.filter_by(
                tenant_id=tenant_id,
                quota_type=quota_type,
            ).first()
            if not quota:
                return True
            if quota.is_exceeded:
                return False
            quota.quota_used += amount
            from app.extensions import db
            db.session.commit()
            return True
        except Exception as e:
            logger.error("Quota consume failed: %s", str(e))
            return False

    def record_access_log(
        self,
        api_key_id: str,
        tenant_id: str,
        endpoint: str,
        method: str,
        status_code: int,
        response_time: Optional[float] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> None:
        """
        记录API访问日志

        每次API调用后记录访问日志，用于调用统计、安全审计和计费依据。
        日志记录失败不影响主流程，仅打印错误日志。

        Args:
            api_key_id: API密钥ID
            tenant_id: 租户ID
            endpoint: API端点路径（如/api/platform/v1/qa）
            method: HTTP方法（GET/POST/PUT/DELETE）
            status_code: HTTP响应状态码
            response_time: 响应时间（秒），用于性能分析
            ip_address: 请求来源IP地址
            user_agent: 请求的User-Agent头
            error_message: 错误信息（仅4xx/5xx响应时记录）
        """
        try:
            from app.models.platform import APIAccessLog
            log = APIAccessLog(
                api_key_id=api_key_id,
                tenant_id=tenant_id,
                endpoint=endpoint,
                method=method,
                status_code=status_code,
                response_time=response_time,
                ip_address=ip_address,
                user_agent=user_agent,
                error_message=error_message,
            )
            from app.extensions import db
            db.session.add(log)
            db.session.commit()
        except Exception as e:
            logger.error("Failed to record API access log: %s", str(e))

    def get_call_stats(
        self,
        tenant_id: str,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """
        获取API调用统计

        根据时间范围聚合租户的API调用数据，包括：
        - 总调用次数和错误次数
        - 错误率（错误次数/总次数）
        - 平均响应时间
        - 按端点分组的调用次数统计

        Args:
            tenant_id: 租户ID
            start_time: 统计开始时间，为None时不限制起始时间
            end_time: 统计结束时间，为None时不限制结束时间

        Returns:
            调用统计数据字典
        """
        try:
            from app.models.platform import APIAccessLog
            query = APIAccessLog.query.filter_by(tenant_id=tenant_id)
            if start_time:
                query = query.filter(APIAccessLog.created_at >= start_time)
            if end_time:
                query = query.filter(APIAccessLog.created_at <= end_time)

            logs = query.all()
            total_calls = len(logs)
            error_calls = sum(1 for l in logs if l.status_code >= 400)
            endpoint_stats = defaultdict(int)
            for log in logs:
                endpoint_stats[log.endpoint] += 1

            avg_response_time = 0.0
            response_times = [l.response_time for l in logs if l.response_time]
            if response_times:
                avg_response_time = sum(response_times) / len(response_times)

            return {
                "total_calls": total_calls,
                "error_calls": error_calls,
                "error_rate": round(error_calls / total_calls, 4) if total_calls > 0 else 0,
                "avg_response_time": round(avg_response_time, 3),
                "endpoint_stats": dict(endpoint_stats),
            }
        except Exception as e:
            logger.error("Failed to get call stats: %s", str(e))
            return {
                "total_calls": 0,
                "error_calls": 0,
                "error_rate": 0,
                "avg_response_time": 0,
                "endpoint_stats": {},
            }

    def generate_api_docs(self) -> Dict[str, Any]:
        """
        生成OpenAPI 3.0规范的API文档

        将API_ENDPOINTS中定义的端点信息转换为OpenAPI 3.0格式的文档。
        每个端点自动添加API Key安全认证要求。

        Returns:
            符合OpenAPI 3.0规范的API文档字典
        """
        spec = dict(API_SPEC)
        paths = {}

        for endpoint in API_ENDPOINTS:
            path = endpoint["path"]
            method = endpoint["method"].lower()

            if path not in paths:
                paths[path] = {}

            path_item = {
                "summary": endpoint["summary"],
                "description": endpoint["description"],
                "tags": [endpoint["category"]],
                "security": [{"ApiKeyAuth": []}],
                "responses": {
                    str(code): {"description": desc}
                    for code, desc in endpoint.get("responses", {}).items()
                },
            }

            if "request_body" in endpoint:
                properties = {}
                required_fields = []
                for field_name, field_def in endpoint["request_body"].items():
                    properties[field_name] = {
                        "type": field_def.get("type", "string"),
                        "description": field_def.get("description", ""),
                    }
                    if field_def.get("required"):
                        required_fields.append(field_name)

                path_item["requestBody"] = {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "properties": properties,
                                "required": required_fields,
                            }
                        }
                    },
                }

            paths[path][method] = path_item

        spec["paths"] = paths
        return spec

    def get_endpoint_list(self) -> List[Dict[str, Any]]:
        """获取API端点列表"""
        return list(API_ENDPOINTS)
