import os

from flask import Flask
from flask_cors import CORS
from app.config import config_map
from app.extensions import db, migrate, limiter, celery, init_celery


def create_app(config_name=None):
    """创建Flask应用实例

    Args:
        config_name: 配置名称，可选值：development/production/testing
            若为None，从FLASK_ENV环境变量读取，未设置时默认development
    """
    if config_name is None:
        config_name = os.environ.get("FLASK_ENV", "development")
    app = Flask(__name__)
    app.config.from_object(config_map[config_name])

    CORS(app, origins=app.config["CORS_ORIGINS"].split(","), supports_credentials=True)

    db.init_app(app)
    migrate.init_app(app, db)
    limiter.init_app(app)
    init_celery(app)

    with app.app_context():
        from app.api import register_blueprints
        from app.middleware import register_middleware

        register_middleware(app)
        register_blueprints(app)

        from app.models import user, knowledge_base, document, chat, audit_log, chunk_registry, department, kb_permission

        if config_name == "testing":
            db.create_all()
        elif os.path.isdir(os.path.join(os.path.dirname(__file__), "..", "migrations")):
            _init_database(app)
        else:
            db.create_all()
            _migrate_email_nullable()
            _migrate_folder_path()
            _migrate_feedback_columns()

        _ensure_super_admin()

        _init_event_bus()
        _init_tracing()
        _init_swagger(app)

    return app


def _init_database(app):
    """
    初始化数据库 - 优先使用Flask-Migrate，回退到create_all+手动迁移

    生产环境应使用 flask db upgrade 进行迁移，
    此处保留手动迁移作为首次部署的兼容方案。
    """
    from flask_migrate import upgrade
    from app.utils.logger import logger

    try:
        upgrade()
        logger.info("Database initialized via Flask-Migrate")
    except Exception as e:
        logger.warning("Flask-Migrate upgrade failed (%s), falling back to create_all", str(e))
        db.create_all()
        _migrate_email_nullable()
        _migrate_folder_path()
        _migrate_feedback_columns()


def _migrate_email_nullable():
    try:
        with db.engine.connect() as conn:
            conn.execute(db.text("UPDATE users SET email = NULL WHERE email = ''"))
            conn.commit()
    except Exception:
        pass


def _migrate_folder_path():
    try:
        with db.engine.connect() as conn:
            dialect = db.engine.dialect.name
            if dialect == "sqlite":
                result = conn.execute(db.text("PRAGMA table_info(documents)"))
                columns = {row[1] for row in result.fetchall()}
            else:
                result = conn.execute(db.text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'documents'"
                ))
                columns = {row[0] for row in result.fetchall()}

            if "folder_path" not in columns:
                conn.execute(db.text("ALTER TABLE documents ADD COLUMN folder_path VARCHAR(500) DEFAULT ''"))
                conn.commit()
    except Exception:
        pass


def _migrate_feedback_columns():
    """为ChatMessage表添加feedback和retrieval_sources列"""
    try:
        with db.engine.connect() as conn:
            dialect = db.engine.dialect.name
            if dialect == "sqlite":
                result = conn.execute(db.text("PRAGMA table_info(chat_messages)"))
                columns = {row[1] for row in result.fetchall()}
            else:
                result = conn.execute(db.text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'chat_messages'"
                ))
                columns = {row[0] for row in result.fetchall()}

            if "feedback" not in columns:
                conn.execute(db.text("ALTER TABLE chat_messages ADD COLUMN feedback VARCHAR(10)"))
            if "retrieval_sources" not in columns:
                conn.execute(db.text("ALTER TABLE chat_messages ADD COLUMN retrieval_sources TEXT"))
            conn.commit()
    except Exception:
        pass


def _ensure_super_admin():
    from app.models.user import User
    import bcrypt

    super_admin = User.query.filter_by(role="super_admin").first()
    if super_admin is None:
        password_hash = bcrypt.hashpw("admin123".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        super_admin = User(
            username="admin",
            email="admin@system.local",
            password_hash=password_hash,
            role="super_admin",
            is_active=True,
        )
        db.session.add(super_admin)
        db.session.commit()


def _init_event_bus():
    """初始化事件总线并注册事件处理器"""
    try:
        from app.core.event_bus import EventBus
        from app.core.event_handlers import register_event_handlers

        bus = EventBus.get_instance()
        register_event_handlers()

        if bus.is_available:
            from app.utils.logger import logger
            logger.info("EventBus initialized with Redis Streams backend")
        else:
            from app.utils.logger import logger
            logger.info("EventBus initialized in fallback mode (sync handlers only)")
    except Exception as e:
        from app.utils.logger import logger
        logger.warning("EventBus initialization failed: %s", str(e))


def _init_tracing():
    """初始化OpenTelemetry链路追踪"""
    try:
        from app.core.tracing import init_tracing
        init_tracing("ida-backend")
    except Exception as e:
        from app.utils.logger import logger
        logger.warning("Tracing initialization failed: %s", str(e))


def _init_swagger(app):
    """初始化Flasgger Swagger API文档"""
    if app.config.get("ENV") == "testing":
        return

    try:
        from flasgger import Swagger

        swagger_config = {
            "headers": [],
            "specs": [
                {
                    "endpoint": "apispec",
                    "route": "/apispec.json",
                    "rule_filter": lambda rule: True,
                    "model_filter": lambda tag: True,
                }
            ],
            "static_url_path": "/flasgger_static",
            "swagger_ui": True,
            "specs_route": "/api/docs/",
        }

        swagger_template = {
            "swagger": "2.0",
            "info": {
                "title": "IDA - Intelligent Document Assistant API",
                "description": "智能文档助手 API 文档，提供知识库管理、文档问答、用户认证等功能",
                "version": "1.0.0",
                "contact": {
                    "name": "IDA Team",
                },
            },
            "host": "localhost:5000",
            "basePath": "/api/v1",
            "schemes": ["http", "https"],
            "securityDefinitions": {
                "BearerAuth": {
                    "type": "apiKey",
                    "name": "Authorization",
                    "in": "header",
                    "description": "JWT Token，格式: Bearer <token>",
                },
                "CookieAuth": {
                    "type": "apiKey",
                    "name": "access_token",
                    "in": "cookie",
                    "description": "HttpOnly Cookie 中的 JWT Token",
                },
            },
        }

        Swagger(app, config=swagger_config, template=swagger_template)
        from app.utils.logger import logger
        logger.info("Swagger API docs initialized at /api/docs/")
    except Exception as e:
        from app.utils.logger import logger
        logger.warning("Swagger initialization failed: %s", str(e))
