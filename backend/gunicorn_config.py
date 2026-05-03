"""
Gunicorn配置文件 - 动态Worker配置

功能：
1. 根据CPU核心数动态计算Worker数量
2. 基于内存限制动态调整Worker数量
3. 支持环境变量覆盖
4. 优雅重启和超时配置
5. 健康检查集成
"""

import multiprocessing
import os


def _get_worker_count() -> int:
    """根据CPU核心数和内存限制动态计算Worker数量"""
    cpu_workers = multiprocessing.cpu_count() * 2 + 1

    memory_limit_mb = int(os.environ.get("MEMORY_LIMIT_MB", "0"))
    if memory_limit_mb > 0:
        worker_memory_mb = int(os.environ.get("WORKER_MEMORY_MB", "256"))
        memory_workers = max(1, memory_limit_mb // worker_memory_mb)
        cpu_workers = min(cpu_workers, memory_workers)

    max_workers = int(os.environ.get("GUNICORN_MAX_WORKERS", "16"))
    return min(cpu_workers, max_workers)


bind = f"0.0.0.0:{os.environ.get('PORT', '5000')}"
workers = int(os.environ.get("GUNICORN_WORKERS", "0")) or _get_worker_count()
worker_class = os.environ.get("GUNICORN_WORKER_CLASS", "gthread")
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
worker_connections = int(os.environ.get("GUNICORN_WORKER_CONNECTIONS", "1000"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "120"))
graceful_timeout = int(os.environ.get("GUNICORN_GRACEFUL_TIMEOUT", "30"))
keepalive = int(os.environ.get("GUNICORN_KEEPALIVE", "5"))
max_requests = int(os.environ.get("GUNICORN_MAX_REQUESTS", "5000"))
max_requests_jitter = int(os.environ.get("GUNICORN_MAX_REQUESTS_JITTER", "500"))
preload_app = os.environ.get("GUNICORN_PRELOAD_APP", "true").lower() == "true"

accesslog = os.environ.get("GUNICORN_ACCESS_LOG", "-")
errorlog = os.environ.get("GUNICORN_ERROR_LOG", "-")
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")

pidfile = os.environ.get("GUNICORN_PID_FILE", "/tmp/gunicorn.pid")
tmp_upload_dir = os.environ.get("GUNICORN_TMP_UPLOAD_DIR", None)


def on_starting(server):
    """服务器启动前的钩子"""
    pass


def post_fork(server, worker):
    """Worker fork后的钩子"""
    server.log.info("Worker spawned (pid: %s)", worker.pid)


def pre_exec(server):
    """exec前的钩子"""
    server.log.info("Forked child, re-executing.")


def when_ready(server):
    """服务器就绪钩子"""
    server.log.info("Gunicorn ready with %d workers", server.num_workers)


def worker_int(server, worker):
    """Worker被中断时的钩子"""
    server.log.info("Worker received INT signal (pid: %s)", worker.pid)


def worker_abort(server, worker):
    """Worker被中止时的钩子"""
    server.log.info("Worker aborted (pid: %s)", worker.pid)
