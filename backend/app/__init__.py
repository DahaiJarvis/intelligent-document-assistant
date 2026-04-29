import os

from flask import Flask
from flask_cors import CORS
from app.config import config_map
from app.extensions import db, limiter, celery, init_celery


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
    limiter.init_app(app)
    init_celery(app)

    with app.app_context():
        from app.api import register_blueprints
        from app.middleware import register_middleware

        register_middleware(app)
        register_blueprints(app)

        from app.models import user, knowledge_base, document, chat, audit_log, chunk_registry, department, kb_permission, platform
        db.create_all()

        _migrate_email_nullable()
        _migrate_folder_path()
        _migrate_platform_uid()

        _ensure_super_admin()

    return app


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


def _migrate_platform_uid():
    """自动迁移：为users表添加platform_uid字段

    统一身份源改造需要新增platform_uid列来关联主平台用户。
    该方法在应用启动时自动检测并添加，无需手动执行SQL。
    """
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

            if "platform_uid" not in columns:
                conn.execute(db.text("ALTER TABLE users ADD COLUMN platform_uid VARCHAR(64)"))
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
