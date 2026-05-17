"""
Flask应用工厂模块

本模块负责创建和初始化Flask应用实例，是整个后端服务的入口点。

主要职责：
1. 创建Flask应用并加载环境配置
2. 初始化扩展（数据库、迁移、限流、Celery）
3. 注册中间件和API蓝图
4. 执行数据库迁移和初始化
5. 确保超级管理员账号存在
6. 初始化事件总线、链路追踪、Swagger文档

使用方式：
    app = create_app("development")
    app.run()
"""

import os
import secrets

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

        _migrate_user_must_change_password()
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
    """数据库迁移：将users表中空字符串email转为NULL，确保email字段可为空"""
    from app.utils.logger import logger
    try:
        with db.engine.connect() as conn:
            conn.execute(db.text("UPDATE users SET email = NULL WHERE email = ''"))
            conn.commit()
    except Exception as e:
        logger.debug("Email nullable migration skipped: %s", str(e))


def _migrate_folder_path():
    """数据库迁移：为documents表添加folder_path列，用于支持文件夹组织文档"""
    from app.utils.logger import logger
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
    except Exception as e:
        logger.debug("Folder path migration skipped: %s", str(e))


def _migrate_feedback_columns():
    """为ChatMessage表添加feedback、质量评估等列，并创建质量评估相关表"""
    from app.utils.logger import logger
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

            new_columns = [
                ("feedback", "VARCHAR(10)"),
                ("retrieval_sources", "TEXT"),
                ("feedback_reason", "VARCHAR(50)"),
                ("feedback_detail", "TEXT"),
                ("conversation_rating", "INTEGER"),
                ("quality_score", "FLOAT"),
                ("quality_level", "VARCHAR(2)"),
                ("quality_details", "TEXT"),
            ]
            for col_name, col_type in new_columns:
                if col_name not in columns:
                    conn.execute(db.text(
                        f"ALTER TABLE chat_messages ADD COLUMN {col_name} {col_type}"
                    ))
            conn.commit()
    except Exception as e:
        logger.debug("Feedback columns migration skipped: %s", str(e))

    _ensure_quality_tables()


def _ensure_quality_tables():
    """确保质量评估相关表存在"""
    from app.utils.logger import logger
    try:
        with db.engine.connect() as conn:
            dialect = db.engine.dialect.name
            if dialect == "sqlite":
                result = conn.execute(db.text(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ))
                tables = {row[0] for row in result.fetchall()}
            else:
                result = conn.execute(db.text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = CURRENT_SCHEMA()"
                ))
                tables = {row[0] for row in result.fetchall()}

            if "quality_evaluations" not in tables:
                conn.execute(db.text("""
                    CREATE TABLE quality_evaluations (
                        id VARCHAR(36) PRIMARY KEY,
                        message_id VARCHAR(36) NOT NULL,
                        session_id VARCHAR(36) NOT NULL,
                        overall_score FLOAT DEFAULT 0,
                        quality_level VARCHAR(2) DEFAULT 'C',
                        accuracy_score FLOAT DEFAULT 0,
                        relevance_score FLOAT DEFAULT 0,
                        completeness_score FLOAT DEFAULT 0,
                        clarity_score FLOAT DEFAULT 0,
                        safety_score FLOAT DEFAULT 0,
                        faithfulness FLOAT DEFAULT 0,
                        hallucination_rate FLOAT DEFAULT 0,
                        answer_relevance FLOAT DEFAULT 0,
                        intent_match BOOLEAN DEFAULT 0,
                        information_coverage FLOAT DEFAULT 0,
                        answer_completeness FLOAT DEFAULT 0,
                        keyword_check_passed BOOLEAN DEFAULT 1,
                        keyword_flags TEXT DEFAULT '[]',
                        sensitive_check_passed BOOLEAN DEFAULT 1,
                        sensitive_categories TEXT DEFAULT '[]',
                        semantic_similarity_aq FLOAT DEFAULT 0,
                        semantic_similarity_ac FLOAT DEFAULT 0,
                        semantic_similarity_cq FLOAT DEFAULT 0,
                        eval_method VARCHAR(20) DEFAULT 'auto',
                        action_taken VARCHAR(20) DEFAULT 'normal',
                        eval_duration_ms FLOAT DEFAULT 0,
                        created_at DATETIME
                    )
                """))
                conn.execute(db.text(
                    "CREATE INDEX ix_quality_evaluations_message_id "
                    "ON quality_evaluations (message_id)"
                ))
                conn.execute(db.text(
                    "CREATE INDEX ix_quality_evaluations_session_id "
                    "ON quality_evaluations (session_id)"
                ))

            if "quality_reviews" not in tables:
                conn.execute(db.text("""
                    CREATE TABLE quality_reviews (
                        id VARCHAR(36) PRIMARY KEY,
                        evaluation_id VARCHAR(36) NOT NULL,
                        message_id VARCHAR(36) NOT NULL,
                        reviewer_id VARCHAR(36) NOT NULL,
                        accuracy_score INTEGER DEFAULT 3,
                        relevance_score INTEGER DEFAULT 3,
                        completeness_score INTEGER DEFAULT 3,
                        clarity_score INTEGER DEFAULT 3,
                        safety_score INTEGER DEFAULT 3,
                        overall_score FLOAT DEFAULT 0,
                        quality_level VARCHAR(2) DEFAULT 'C',
                        review_notes TEXT DEFAULT '',
                        issue_type VARCHAR(30) DEFAULT '',
                        root_cause VARCHAR(30) DEFAULT '',
                        review_round INTEGER DEFAULT 1,
                        is_calibration BOOLEAN DEFAULT 0,
                        disagreement_with_auto FLOAT DEFAULT 0,
                        created_at DATETIME
                    )
                """))
                conn.execute(db.text(
                    "CREATE INDEX ix_quality_reviews_evaluation_id "
                    "ON quality_reviews (evaluation_id)"
                ))
                conn.execute(db.text(
                    "CREATE INDEX ix_quality_reviews_message_id "
                    "ON quality_reviews (message_id)"
                ))
                conn.execute(db.text(
                    "CREATE INDEX ix_quality_reviews_reviewer_id "
                    "ON quality_reviews (reviewer_id)"
                ))

            if "quality_daily_stats" not in tables:
                conn.execute(db.text("""
                    CREATE TABLE quality_daily_stats (
                        id VARCHAR(36) PRIMARY KEY,
                        stat_date DATE NOT NULL,
                        total_answers INTEGER DEFAULT 0,
                        auto_evaluated INTEGER DEFAULT 0,
                        llm_judged INTEGER DEFAULT 0,
                        manual_reviewed INTEGER DEFAULT 0,
                        level_a_count INTEGER DEFAULT 0,
                        level_b_count INTEGER DEFAULT 0,
                        level_c_count INTEGER DEFAULT 0,
                        level_d_count INTEGER DEFAULT 0,
                        level_e_count INTEGER DEFAULT 0,
                        avg_overall_score FLOAT DEFAULT 0,
                        avg_accuracy FLOAT DEFAULT 0,
                        avg_relevance FLOAT DEFAULT 0,
                        avg_completeness FLOAT DEFAULT 0,
                        avg_clarity FLOAT DEFAULT 0,
                        avg_safety FLOAT DEFAULT 0,
                        total_positive INTEGER DEFAULT 0,
                        total_negative INTEGER DEFAULT 0,
                        positive_rate FLOAT DEFAULT 0,
                        hallucination_rate FLOAT DEFAULT 0,
                        blocked_count INTEGER DEFAULT 0,
                        feedback_reason_distribution TEXT DEFAULT '{}',
                        created_at DATETIME,
                        updated_at DATETIME
                    )
                """))
                conn.execute(db.text(
                    "CREATE UNIQUE INDEX ix_quality_daily_stats_stat_date "
                    "ON quality_daily_stats (stat_date)"
                ))

            conn.commit()
    except Exception as e:
        logger.debug("Quality tables migration skipped: %s", str(e))


def _migrate_user_must_change_password():
    """为users表添加must_change_password列"""
    from app.utils.logger import logger
    try:
        with db.engine.connect() as conn:
            dialect = db.engine.dialect.name
            if dialect == "sqlite":
                result = conn.execute(db.text("PRAGMA table_info(users)"))
                columns = {row[1] for row in result.fetchall()}
            else:
                result = conn.execute(db.text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'users'"
                ))
                columns = {row[0] for row in result.fetchall()}

            if "must_change_password" not in columns:
                conn.execute(db.text(
                    "ALTER TABLE users ADD COLUMN must_change_password BOOLEAN DEFAULT 0"
                ))
                conn.commit()
                logger.info("Added must_change_password column to users table")
    except Exception as e:
        logger.debug("must_change_password migration skipped: %s", str(e))


def _ensure_super_admin():
    """确保超级管理员账号存在，首次启动时自动创建admin用户

    密码来源优先级：
    1. ADMIN_INITIAL_PASSWORD环境变量
    2. 自动生成随机密码并打印到日志

    首次登录后需修改密码（must_change_password=True）
    """
    from app.models.user import User
    import bcrypt
    from app.utils.logger import logger

    super_admin = User.query.filter_by(role="super_admin").first()
    if super_admin is None:
        initial_password = os.environ.get("ADMIN_INITIAL_PASSWORD", "")
        if not initial_password:
            initial_password = secrets.token_hex(8)
            logger.warning(
                "ADMIN_INITIAL_PASSWORD not set, generated random password for admin: %s",
                initial_password,
            )
            logger.warning(
                "Please set ADMIN_INITIAL_PASSWORD environment variable "
                "and change the password after first login!"
            )

        password_hash = bcrypt.hashpw(initial_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        super_admin = User(
            username="admin",
            email="admin@system.local",
            password_hash=password_hash,
            role="super_admin",
            is_active=True,
            must_change_password=True,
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
