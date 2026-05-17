"""
应用配置模块

本模块负责管理智能文档助手(IDA)的所有配置项，包括：
- 数据库连接配置（SQLite/PostgreSQL）
- LLM供应商配置（DashScope/OpenAI/Claude/Ollama）
- 向量存储配置（ChromaDB持久化目录）
- JWT认证配置（RS256非对称密钥）
- Redis/Celery异步任务配置
- MCP Server配置
- 平台JWT认证配置（OIDC/JWKS）
- 文档处理参数（分块大小、相似度阈值等）
- 安全与限流配置

配置优先级：环境变量 > 配置文件默认值
运行环境：development / production / testing，通过FLASK_ENV环境变量切换
"""

import os
import secrets
import logging

logger = logging.getLogger(__name__)

# 项目基础目录和数据目录
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA_DIR = os.path.join(BASE_DIR, "data")
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(INSTANCE_DIR, exist_ok=True)


def _load_or_create_secret_key(key_name: str, file_name: str) -> str:
    """
    加载或创建持久化密钥

    解决问题：重启服务后密钥变化导致JWT失效

    方案：
    1. 首次启动时生成随机密钥并保存到文件
    2. 后续启动时从文件加载，确保密钥不变
    3. 文件权限设置为仅所有者可读写（0o600）
    """
    env_value = os.environ.get(key_name)
    if env_value:
        return env_value

    secret_file = os.path.join(INSTANCE_DIR, file_name)
    if os.path.exists(secret_file):
        with open(secret_file, "r") as f:
            key = f.read().strip()
        if key:
            return key

    key = secrets.token_hex(32)
    with open(secret_file, "w") as f:
        f.write(key)
    try:
        os.chmod(secret_file, 0o600)
    except OSError:
        pass
    return key


def _load_rsa_key(key_name: str, file_name: str) -> str:
    """加载RSA密钥（PEM格式）

    优先从环境变量读取，未配置时从instance/keys目录加载PEM文件。
    用于JWT的RS256签发和验证。

    Args:
        key_name: 环境变量名
        file_name: 密钥文件名（位于instance/keys/目录下）

    Returns:
        PEM格式的密钥字符串
    """
    env_value = os.environ.get(key_name)
    if env_value:
        return env_value

    key_file = os.path.join(INSTANCE_DIR, "keys", file_name)
    if os.path.exists(key_file):
        with open(key_file, "r") as f:
            return f.read().strip()

    logger.warning("RSA key not found: env=%s, file=%s", key_name, key_file)
    return ""


class Config:
    """
    基础配置类 - 包含所有环境共用的配置项

    配置分类：
    - 数据库：SQLAlchemy连接池、SQLite/PostgreSQL切换
    - LLM：主供应商和备用供应商的API Key、模型名称、API Base
    - 向量存储：ChromaDB持久化目录、上传文件目录
    - JWT认证：RS256非对称密钥、Token过期时间
    - Redis/Celery：消息队列和异步任务配置
    - MCP Server：工具调用服务端口、并发控制、超时设置
    - 平台认证：OIDC/JWKS公钥验证、Token签发者/受众校验
    - 文档处理：分块大小、重叠长度、Top-K、相似度阈值
    - 安全：登录失败锁定、限流策略、CORS白名单
    """

    # Flask密钥，用于Session签名等，持久化到instance/.secret_key文件
    SECRET_KEY = _load_or_create_secret_key("SECRET_KEY", ".secret_key")

    # SQLAlchemy数据库连接配置
    # 默认使用SQLite，生产环境应切换为PostgreSQL
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URI",
        f"sqlite:///{os.path.join(DATA_DIR, 'intelligent_doc_assistant.db')}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False  # 关闭修改追踪，减少内存开销
    SQLALCHEMY_ENGINE_OPTIONS = {  # 数据库连接池配置
        "pool_size": int(os.environ.get("DB_POOL_SIZE", 10)),  # 连接池大小
        "max_overflow": int(os.environ.get("DB_MAX_OVERFLOW", 20)),  # 超出连接池的最大溢出连接数
        "pool_timeout": int(os.environ.get("DB_POOL_TIMEOUT", 30)),  # 获取连接超时时间(秒)
        "pool_recycle": int(os.environ.get("DB_POOL_RECYCLE", 3600)),  # 连接回收时间(秒)
        "pool_pre_ping": True,  # 每次从池中取连接时先检测连接是否有效
        "echo": os.environ.get("DB_ECHO", "false").lower() == "true",  # 是否打印SQL语句
    }

    # ---- LLM供应商配置 ----
    # DashScope（阿里云通义千问）- 默认主供应商
    DASHSCOPE_API_KEY = os.environ.get("DASHSCOPE_API_KEY", "")
    DASHSCOPE_MODEL_NAME = os.environ.get("DASHSCOPE_MODEL_NAME", "qwen-plus")
    DASHSCOPE_EMBEDDING_MODEL = os.environ.get(
        "DASHSCOPE_EMBEDDING_MODEL", "text-embedding-v2"
    )

    # LLM供应商选择和降级配置
    LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "dashscope")  # 主供应商
    LLM_FALLBACK_PROVIDERS = os.environ.get("LLM_FALLBACK_PROVIDERS", "")  # 备用供应商(逗号分隔)

    # OpenAI配置
    OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
    OPENAI_MODEL_NAME = os.environ.get("OPENAI_MODEL_NAME", "gpt-4")
    OPENAI_API_BASE = os.environ.get("OPENAI_API_BASE", "https://api.openai.com/v1")

    # Claude配置
    CLAUDE_API_KEY = os.environ.get("CLAUDE_API_KEY", "")
    CLAUDE_MODEL_NAME = os.environ.get("CLAUDE_MODEL_NAME", "claude-3-sonnet-20240229")
    CLAUDE_API_BASE = os.environ.get("CLAUDE_API_BASE", "https://api.anthropic.com")

    # Ollama配置（本地部署）
    OLLAMA_API_KEY = os.environ.get("OLLAMA_API_KEY", "")
    OLLAMA_MODEL_NAME = os.environ.get("OLLAMA_MODEL_NAME", "qwen2")
    OLLAMA_API_BASE = os.environ.get("OLLAMA_API_BASE", "http://localhost:11434")

    # Tavily搜索API Key（用于Agent联网搜索工具）
    TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "")

    # ---- 向量存储与文件上传配置 ----
    CHROMA_PERSIST_DIR = os.environ.get(  # ChromaDB向量数据持久化目录
        "CHROMA_PERSIST_DIR", os.path.join(DATA_DIR, "chroma_db")
    )
    UPLOAD_DIR = os.environ.get("UPLOAD_DIR", os.path.join(DATA_DIR, "uploads"))  # 文件上传目录
    MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 上传文件大小限制: 50MB
    ALLOWED_EXTENSIONS = {"pdf", "docx", "doc", "xlsx", "xls", "md", "txt", "csv"}  # 允许的文件类型

    # ---- 本地JWT配置（RS256非对称密钥） ----
    # RSA私钥（PEM格式），用于签发Access Token和Refresh Token
    JWT_PRIVATE_KEY = _load_rsa_key("JWT_PRIVATE_KEY", "jwt_private.pem")
    # RSA公钥（PEM格式），用于验证Token签名
    JWT_PUBLIC_KEY = _load_rsa_key("JWT_PUBLIC_KEY", "jwt_public.pem")
    JWT_ACCESS_TOKEN_EXPIRES = int(
        os.environ.get("JWT_ACCESS_TOKEN_EXPIRES", 3600)
    )
    JWT_REFRESH_TOKEN_EXPIRES = int(
        os.environ.get("JWT_REFRESH_TOKEN_EXPIRES", 604800)
    )

    # ---- Redis与Celery异步任务配置 ----
    REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")  # Redis连接地址
    CACHE_TYPE = os.environ.get("CACHE_TYPE", "simple")  # 缓存类型: simple/redis
    CACHE_DEFAULT_TIMEOUT = int(os.environ.get("CACHE_DEFAULT_TIMEOUT", 300))  # 缓存默认过期时间(秒)

    # Celery消息队列配置
    CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", os.environ.get("REDIS_URL", "redis://localhost:6379/0"))  # Broker地址
    CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", os.environ.get("REDIS_URL", "redis://localhost:6379/1"))  # 结果存储后端
    CELERY_TASK_SERIALIZER = "json"  # 任务序列化格式
    CELERY_RESULT_SERIALIZER = "json"  # 结果序列化格式
    CELERY_ACCEPT_CONTENT = ["json"]  # 接受的内容类型
    CELERY_TIMEZONE = "Asia/Shanghai"  # 时区
    CELERY_ENABLE_UTC = True  # 启用UTC时间
    CELERY_TASK_TRACK_STARTED = True  # 跟踪任务启动状态
    CELERY_TASK_TIME_LIMIT = int(os.environ.get("CELERY_TASK_TIME_LIMIT", 600))  # 任务硬超时(秒)
    CELERY_TASK_SOFT_TIME_LIMIT = int(os.environ.get("CELERY_TASK_SOFT_TIME_LIMIT", 540))  # 任务软超时(秒)，触发异常
    CELERY_WORKER_MAX_TASKS_PER_CHILD = int(os.environ.get("CELERY_WORKER_MAX_TASKS_PER_CHILD", 1000))  # Worker进程最大任务数
    CELERY_WORKER_PREFETCH_MULTIPLIER = int(os.environ.get("CELERY_WORKER_PREFETCH_MULTIPLIER", 1))  # Worker预取任务数

    # Celery定时任务调度配置
    CELERYBEAT_SCHEDULE = {
        "enforce-data-retention": {  # 数据保留策略执行
            "task": "tasks.enforce_data_retention",
            "schedule": 86400,  # 每天执行一次
            "options": {"queue": "scheduled"},
        },
        "evaluate-alert-rules": {  # 告警规则评估
            "task": "tasks.evaluate_alert_rules",
            "schedule": 60,  # 每分钟执行一次
            "options": {"queue": "scheduled"},
        },
        "check-degradation-recovery": {  # 降级恢复检测
            "task": "tasks.check_degradation_recovery",
            "schedule": 300,  # 每5分钟执行一次
            "options": {"queue": "scheduled"},
        },
    }

    # ---- 安全与限流配置 ----
    RATE_LIMIT_DEFAULT = os.environ.get("RATE_LIMIT_DEFAULT", "60/minute")  # 默认API限流
    RATE_LIMIT_LOGIN = os.environ.get("RATE_LIMIT_LOGIN", "5/minute")  # 登录接口限流

    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")  # 日志级别
    LOG_DIR = os.environ.get("LOG_DIR", "data/logs")  # 日志文件目录

    # ---- 文档处理与检索参数 ----
    EMBEDDING_DIMENSION = int(os.environ.get("EMBEDDING_DIMENSION", 1024))  # 向量维度
    CHUNK_SIZE = int(os.environ.get("CHUNK_SIZE", 512))  # 文档分块大小(字符数)
    CHUNK_OVERLAP = int(os.environ.get("CHUNK_OVERLAP", 50))  # 分块重叠字符数
    TOP_K = int(os.environ.get("TOP_K", 5))  # 检索返回的最相关文档数
    SIMILARITY_THRESHOLD = float(os.environ.get("SIMILARITY_THRESHOLD", 0.5))  # 相似度阈值

    AGENT_MAX_ITERATIONS = int(os.environ.get("AGENT_MAX_ITERATIONS", 5))  # Agent最大推理迭代次数
    RRF_K = int(os.environ.get("RRF_K", 60))  # RRF(Reciprocal Rank Fusion)参数K

    # ---- 登录安全配置 ----
    MAX_LOGIN_ATTEMPTS = int(os.environ.get("MAX_LOGIN_ATTEMPTS", 5))  # 最大登录失败次数
    LOGIN_LOCKOUT_DURATION = int(os.environ.get("LOGIN_LOCKOUT_DURATION", 900))  # 锁定时长(秒)

    # ---- CORS跨域配置 ----
    CORS_ORIGINS = os.environ.get(  # 允许的前端域名(逗号分隔)
        "CORS_ORIGINS",
        "http://localhost:5173,http://localhost:8000",
    )

    # ---- MCP Server配置 ----
    # MCP Server独立端口，通过SSE协议与Agent通信
    MCP_PORT = int(os.environ.get("MCP_PORT", 9010))
    # 单Key模式API Key（向后兼容），生产环境推荐使用MCP_API_KEYS
    MCP_API_KEY = os.environ.get("MCP_API_KEY", "")
    # MCP Server最大并发调用数，超出排队等待
    MCP_MAX_CONCURRENT_CALLS = int(os.environ.get("MCP_MAX_CONCURRENT_CALLS", 50))
    # MCP工具调用超时时间（秒），超时返回错误
    MCP_CALL_TIMEOUT = int(os.environ.get("MCP_CALL_TIMEOUT", 30))
    # 启用的MCP工具列表，逗号分隔，留空表示全部启用
    MCP_ENABLED_TOOLS = os.environ.get("MCP_ENABLED_TOOLS", "")

    # ---- 平台JWT认证配置（RS256非对称密钥） ----
    # 主平台RSA公钥（PEM格式），用于验证平台签发的映射Token
    PLATFORM_JWT_PUBLIC_KEY = os.environ.get("PLATFORM_JWT_PUBLIC_KEY", "")
    # 平台Token签发者标识，验证iss字段
    PLATFORM_JWT_ISSUER = os.environ.get(
        "PLATFORM_JWT_ISSUER", "multi-agent-platform"
    )
    # 平台Token受众标识，验证aud字段，确保Token是签发给本系统
    PLATFORM_JWT_AUDIENCE = os.environ.get("PLATFORM_JWT_AUDIENCE", "ida-service")
    # 主平台JWKS Endpoint，用于动态获取公钥验证OIDC Token
    # 优先使用JWKS动态获取公钥，PLATFORM_JWT_PUBLIC_KEY作为fallback
    PLATFORM_JWKS_URI = os.environ.get(
        "PLATFORM_JWKS_URI",
        "http://localhost:8000/.well-known/jwks.json",
    )
    # JWKS缓存时间（秒），过期后重新从Endpoint拉取
    PLATFORM_JWKS_CACHE_TTL = int(os.environ.get("PLATFORM_JWKS_CACHE_TTL", 3600))


class DevelopmentConfig(Config):
    """开发环境配置 - 启用DEBUG模式，使用SQLite，无连接池限制"""
    DEBUG = True
    SQLALCHEMY_ENGINE_OPTIONS = {}


class ProductionConfig(Config):
    """生产环境配置 - 关闭DEBUG，使用PostgreSQL，优化连接池参数"""
    DEBUG = False
    FORCE_HTTPS = True
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URI",
        "postgresql://ida:ida_password@localhost:5432/intelligent_doc_assistant",
    )
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_size": int(os.environ.get("DB_POOL_SIZE", 20)),
        "max_overflow": int(os.environ.get("DB_MAX_OVERFLOW", 40)),
        "pool_timeout": int(os.environ.get("DB_POOL_TIMEOUT", 30)),
        "pool_recycle": int(os.environ.get("DB_POOL_RECYCLE", 1800)),
        "pool_pre_ping": True,
        "echo": False,
    }


class TestingConfig(Config):
    """测试环境配置 - 使用内存SQLite，无持久化"""
    DEBUG = True
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_ENGINE_OPTIONS = {}


# 配置映射表，根据FLASK_ENV环境变量选择对应配置类
config_map = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
