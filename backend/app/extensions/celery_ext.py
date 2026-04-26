from celery import Celery

celery = Celery()


def init_celery(app):
    """
    初始化Celery实例并与Flask应用上下文集成

    集成策略：
    1. 从Flask配置加载Celery broker/backend等参数
    2. 每个任务执行时自动推送Flask应用上下文，
       确保任务内可访问current_app、db等Flask对象
    3. 使用Task基类实现上下文自动管理

    启动Worker命令：
        celery -A app.extensions.celery worker --loglevel=info
    """
    celery.config_from_object(app.config, namespace="CELERY")

    class ContextTask(celery.Task):
        abstract = True

        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

    celery.Task = ContextTask
    return celery
