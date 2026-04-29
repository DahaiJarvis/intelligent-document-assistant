"""
平台用户关联迁移工具 - 为现有IDA用户关联主平台身份

使用方法：
    cd backend
    python -m app.scripts.migrate_platform_uid

迁移策略：
1. 遍历主平台用户列表，在IDA中创建或关联对应用户
2. 为已有IDA用户设置platform_uid（如super_admin关联到admin001）
3. 可选：将知识库owner转移给平台关联用户

注意事项：
- 迁移前请确保数据库已备份
- 迁移过程中IDA独立登录不受影响
- 已关联platform_uid的用户不会重复处理
- 脚本独立于Flask应用运行，不依赖celery等可选扩展
"""

import sys
import os
import uuid

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import bcrypt
import secrets

PLATFORM_USER_STORE = {
    "admin001": {"role": "admin", "name": "系统管理员"},
    "mgr001": {"role": "manager", "name": "部门经理"},
    "hr001": {"role": "hr_specialist", "name": "HR专员"},
    "fin001": {"role": "finance", "name": "财务人员"},
    "emp001": {"role": "employee", "name": "普通员工"},
}

PLATFORM_ROLE_MAPPING = {
    "admin": "super_admin",
    "manager": "admin",
    "employee": "user",
    "hr_specialist": "user",
    "finance": "user",
    "viewer": "viewer",
}

IDA_USER_PLATFORM_MAPPING = {
    "super_admin": "admin001",
    "admin": "admin001",
    "user": "emp001",
}


def migrate():
    from flask import Flask
    from flask_sqlalchemy import SQLAlchemy
    from sqlalchemy import inspect, text

    db = SQLAlchemy()

    app = Flask(__name__)
    backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    db_path = os.path.join(backend_dir, "data", "intelligent_doc_assistant.db")
    db_uri = os.environ.get("DATABASE_URI", f"sqlite:///{db_path}")
    app.config["SQLALCHEMY_DATABASE_URI"] = db_uri
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    db.init_app(app)

    with app.app_context():
        inspector = inspect(db.engine)
        if "users" not in inspector.get_table_names():
            print("错误: users表不存在，请先启动IDA应用初始化数据库")
            return

        columns_info = {col["name"]: col for col in inspector.get_columns("users")}
        if "platform_uid" not in columns_info:
            print("添加platform_uid列...")
            with db.engine.connect() as conn:
                conn.execute(text("ALTER TABLE users ADD COLUMN platform_uid VARCHAR(64)"))
                conn.commit()
            print("platform_uid列添加完成")

        email_nullable = columns_info.get("email", {}).get("nullable", False)

        class User(db.Model):
            __tablename__ = "users"
            __table_args__ = {"extend_existing": True}
            id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
            username = db.Column(db.String(80), unique=True, nullable=False)
            email = db.Column(db.String(120), unique=True, nullable=email_nullable)
            password_hash = db.Column(db.String(128), nullable=False)
            role = db.Column(db.String(20), nullable=False, default="user")
            platform_uid = db.Column(db.String(64), unique=True, nullable=True)
            is_active = db.Column(db.Boolean, default=True)

        print("=" * 60)
        print("平台用户关联迁移工具")
        print("=" * 60)

        total_created = 0
        total_linked = 0
        total_skipped = 0

        for platform_uid, info in PLATFORM_USER_STORE.items():
            platform_role = info["role"]
            mapped_role = PLATFORM_ROLE_MAPPING.get(platform_role, "user")

            existing = User.query.filter_by(platform_uid=platform_uid).first()
            if existing:
                print(f"  跳过 {platform_uid}（已关联到IDA用户 {existing.username}）")
                total_skipped += 1
                continue

            username = f"platform_{platform_uid}"
            existing_by_name = User.query.filter_by(username=username).first()
            if existing_by_name:
                existing_by_name.platform_uid = platform_uid
                if existing_by_name.role != mapped_role:
                    existing_by_name.role = mapped_role
                db.session.commit()
                print(f"  关联 {platform_uid} -> 已有用户 {username}（角色: {mapped_role}）")
                total_linked += 1
                continue

            random_password = secrets.token_hex(32)
            password_hash = bcrypt.hashpw(random_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

            email_value = f"{username}@platform.local" if not email_nullable else None

            user = User(
                id=str(uuid.uuid4()),
                username=username,
                email=email_value,
                password_hash=password_hash,
                role=mapped_role,
                platform_uid=platform_uid,
                is_active=True,
            )
            db.session.add(user)
            db.session.commit()
            print(f"  创建 {platform_uid} -> 新用户 {username}（角色: {mapped_role}）")
            total_created += 1

        print()
        print("为现有IDA用户关联平台身份:")
        for ida_role, platform_uid in IDA_USER_PLATFORM_MAPPING.items():
            ida_user = User.query.filter_by(role=ida_role, platform_uid=None).first()
            if ida_user:
                existing_link = User.query.filter_by(platform_uid=platform_uid).first()
                if existing_link and existing_link.id != ida_user.id:
                    print(f"  跳过 {ida_user.username}（platform_uid={platform_uid}已被 {existing_link.username} 占用）")
                    continue
                ida_user.platform_uid = platform_uid
                db.session.commit()
                print(f"  关联 IDA用户 {ida_user.username} -> platform_uid={platform_uid}")
            else:
                print(f"  跳过角色 {ida_role}（无未关联用户或已关联）")

        print()
        print("=" * 60)
        print(f"迁移完成: 创建={total_created}, 关联={total_linked}, 跳过={total_skipped}")
        print("=" * 60)


if __name__ == "__main__":
    migrate()
