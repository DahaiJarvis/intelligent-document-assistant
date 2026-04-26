import os
import secrets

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


class Config:
    SECRET_KEY = _load_or_create_secret_key("SECRET_KEY", ".secret_key")
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URI",
        f"sqlite:///{os.path.join(DATA_DIR, 'intelligent_doc_assistant.db')}",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_size": int(os.environ.get("DB_POOL_SIZE", 10)),
        "max_overflow": int(os.environ.get("DB_MAX_OVERFLOW", 20)),
        "pool_timeout": int(os.environ.get("DB_POOL_TIMEOUT", 30)),
        "pool_recycle": int(os.environ.get("DB_POOL_RECYCLE", 3600)),
        "pool_pre_ping": True,
        "echo": os.environ.get("DB_ECHO", "false").lower() == "true",
    }

    DASHSCOPE_API_KEY = os.environ.get("DASHSCOPE_API_KEY", "")
    DASHSCOPE_MODEL_NAME = os.environ.get("DASHSCOPE_MODEL_NAME", "qwen-plus")
    DASHSCOPE_EMBEDDING_MODEL = os.environ.get(
        "DASHSCOPE_EMBEDDING_MODEL", "text-embedding-v2"
    )

    LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "dashscope")
    LLM_FALLBACK_PROVIDERS = os.environ.get("LLM_FALLBACK_PROVIDERS", "")

    OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
    OPENAI_MODEL_NAME = os.environ.get("OPENAI_MODEL_NAME", "gpt-4")
    OPENAI_API_BASE = os.environ.get("OPENAI_API_BASE", "https://api.openai.com/v1")

    CLAUDE_API_KEY = os.environ.get("CLAUDE_API_KEY", "")
    CLAUDE_MODEL_NAME = os.environ.get("CLAUDE_MODEL_NAME", "claude-3-sonnet-20240229")
    CLAUDE_API_BASE = os.environ.get("CLAUDE_API_BASE", "https://api.anthropic.com")

    OLLAMA_API_KEY = os.environ.get("OLLAMA_API_KEY", "")
    OLLAMA_MODEL_NAME = os.environ.get("OLLAMA_MODEL_NAME", "qwen2")
    OLLAMA_API_BASE = os.environ.get("OLLAMA_API_BASE", "http://localhost:11434")

    TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "")

    CHROMA_PERSIST_DIR = os.environ.get(
        "CHROMA_PERSIST_DIR", os.path.join(DATA_DIR, "chroma_db")
    )
    UPLOAD_DIR = os.environ.get("UPLOAD_DIR", os.path.join(DATA_DIR, "uploads"))
    MAX_CONTENT_LENGTH = 50 * 1024 * 1024
    ALLOWED_EXTENSIONS = {"pdf", "docx", "doc", "xlsx", "xls", "md", "txt", "csv"}

    JWT_SECRET_KEY = _load_or_create_secret_key("JWT_SECRET_KEY", ".jwt_secret_key")
    JWT_ACCESS_TOKEN_EXPIRES = int(
        os.environ.get("JWT_ACCESS_TOKEN_EXPIRES", 3600)
    )
    JWT_REFRESH_TOKEN_EXPIRES = int(
        os.environ.get("JWT_REFRESH_TOKEN_EXPIRES", 604800)
    )

    REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    CACHE_TYPE = os.environ.get("CACHE_TYPE", "simple")
    CACHE_DEFAULT_TIMEOUT = int(os.environ.get("CACHE_DEFAULT_TIMEOUT", 300))

    CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", os.environ.get("REDIS_URL", "redis://localhost:6379/1"))
    CELERY_TASK_SERIALIZER = "json"
    CELERY_RESULT_SERIALIZER = "json"
    CELERY_ACCEPT_CONTENT = ["json"]
    CELERY_TIMEZONE = "Asia/Shanghai"
    CELERY_ENABLE_UTC = True
    CELERY_TASK_TRACK_STARTED = True
    CELERY_TASK_TIME_LIMIT = int(os.environ.get("CELERY_TASK_TIME_LIMIT", 600))
    CELERY_TASK_SOFT_TIME_LIMIT = int(os.environ.get("CELERY_TASK_SOFT_TIME_LIMIT", 540))
    CELERY_WORKER_MAX_TASKS_PER_CHILD = int(os.environ.get("CELERY_WORKER_MAX_TASKS_PER_CHILD", 1000))
    CELERY_WORKER_PREFETCH_MULTIPLIER = int(os.environ.get("CELERY_WORKER_PREFETCH_MULTIPLIER", 1))

    RATE_LIMIT_DEFAULT = os.environ.get("RATE_LIMIT_DEFAULT", "60/minute")
    RATE_LIMIT_LOGIN = os.environ.get("RATE_LIMIT_LOGIN", "5/minute")

    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
    LOG_DIR = os.environ.get("LOG_DIR", "data/logs")

    EMBEDDING_DIMENSION = int(os.environ.get("EMBEDDING_DIMENSION", 1536))
    CHUNK_SIZE = int(os.environ.get("CHUNK_SIZE", 512))
    CHUNK_OVERLAP = int(os.environ.get("CHUNK_OVERLAP", 50))
    TOP_K = int(os.environ.get("TOP_K", 5))
    SIMILARITY_THRESHOLD = float(os.environ.get("SIMILARITY_THRESHOLD", 0.5))

    AGENT_MAX_ITERATIONS = int(os.environ.get("AGENT_MAX_ITERATIONS", 5))
    RRF_K = int(os.environ.get("RRF_K", 60))

    MAX_LOGIN_ATTEMPTS = int(os.environ.get("MAX_LOGIN_ATTEMPTS", 5))
    LOGIN_LOCKOUT_DURATION = int(os.environ.get("LOGIN_LOCKOUT_DURATION", 900))

    CORS_ORIGINS = os.environ.get("CORS_ORIGINS", "http://localhost:5173")


class DevelopmentConfig(Config):
    DEBUG = True
    SQLALCHEMY_ENGINE_OPTIONS = {}


class ProductionConfig(Config):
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
    DEBUG = True
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_ENGINE_OPTIONS = {}


config_map = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}
