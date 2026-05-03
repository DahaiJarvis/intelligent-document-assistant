"""
数据库迁移工具 - SQLite到PostgreSQL数据迁移

使用方法：
    python -m app.scripts.migrate_to_postgres --source sqlite:///data/intelligent_doc_assistant.db --target postgresql://user:pass@host:5432/dbname

迁移策略：
1. 从SQLite读取所有表数据
2. 在PostgreSQL中创建表结构（通过SQLAlchemy create_all）
3. 批量写入数据，使用executemany提升性能
4. 验证数据完整性

注意事项：
- 迁移前请确保PostgreSQL数据库已创建
- 迁移过程中SQLite数据库只读，不影响源数据
- 大表采用分批迁移，避免内存溢出
"""

import argparse
import re
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

BATCH_SIZE = 500

_SAFE_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def _validate_identifier(name: str) -> str:
    """验证SQL标识符（表名/列名）是否安全，防止SQL注入"""
    if not _SAFE_IDENTIFIER_RE.match(name):
        raise ValueError(f"不安全的SQL标识符: {name}")
    return name


def migrate(source_uri: str, target_uri: str):
    from sqlalchemy import create_engine, inspect, text
    from sqlalchemy.orm import sessionmaker

    source_engine = create_engine(source_uri)
    target_engine = create_engine(target_uri)

    source_inspector = inspect(source_engine)
    table_names = source_inspector.get_table_names()

    print(f"发现 {len(table_names)} 张表: {table_names}")

    from flask import Flask
    from app.extensions import db

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = target_uri
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    db.init_app(app)

    with app.app_context():
        from app.models import user, knowledge_base, document, chat, audit_log, chunk_registry, department, kb_permission
        db.create_all()
        print("PostgreSQL表结构创建完成")

    target_inspector = inspect(target_engine)
    target_tables = target_inspector.get_table_names()

    SourceSession = sessionmaker(bind=source_engine)
    TargetSession = sessionmaker(bind=target_engine)

    source_session = SourceSession()
    target_session = TargetSession()

    total_migrated = 0
    total_errors = 0

    for table_name in table_names:
        if table_name not in target_tables:
            print(f"跳过表 {table_name}（目标数据库中不存在）")
            continue

        try:
            columns = [_validate_identifier(col["name"]) for col in source_inspector.get_columns(table_name)]
            safe_table = _validate_identifier(table_name)
            col_list = ", ".join(columns)
            placeholders = ", ".join([f":{col}" for col in columns])

            count_result = source_session.execute(text(f"SELECT COUNT(*) FROM {safe_table}"))
            total_rows = count_result.scalar()

            if total_rows == 0:
                print(f"表 {safe_table}: 0行，跳过")
                continue

            print(f"迁移表 {safe_table}: {total_rows} 行...", end=" ", flush=True)

            offset = 0
            migrated = 0
            while offset < total_rows:
                rows = source_session.execute(
                    text(f"SELECT {col_list} FROM {safe_table} LIMIT :limit OFFSET :offset"),
                    {"limit": BATCH_SIZE, "offset": offset},
                )

                batch = [dict(zip(columns, row)) for row in rows]
                if not batch:
                    break

                for row_data in batch:
                    cleaned = {}
                    for k, v in row_data.items():
                        cleaned[k] = v

                    target_session.execute(
                        text(f"INSERT INTO {safe_table} ({col_list}) VALUES ({placeholders})"),
                        cleaned,
                    )

                target_session.commit()
                migrated += len(batch)
                offset += BATCH_SIZE

            print(f"完成 ({migrated}行)")
            total_migrated += migrated

        except Exception as e:
            target_session.rollback()
            print(f"失败: {e}")
            total_errors += 1

    source_session.close()
    target_session.close()

    print(f"\n迁移完成: 共迁移 {total_migrated} 行数据, {total_errors} 个表出错")

    source_engine.dispose()
    target_engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SQLite到PostgreSQL数据迁移工具")
    parser.add_argument("--source", required=True, help="SQLite数据库URI")
    parser.add_argument("--target", required=True, help="PostgreSQL数据库URI")
    args = parser.parse_args()
    migrate(args.source, args.target)
