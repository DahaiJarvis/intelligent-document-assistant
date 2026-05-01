"""
Celery Worker启动入口

确保Flask应用上下文在Worker启动时正确初始化，
从而加载正确的broker/backend配置和任务注册。

启动命令：
    celery -A app.celery_app worker --loglevel=info
"""
from app import create_app
from app.extensions import celery as _celery

flask_app = create_app()

import app.tasks  # noqa: F401, E402

celery = _celery
