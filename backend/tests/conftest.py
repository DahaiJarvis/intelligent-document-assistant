import pytest
from app import create_app
from app.extensions import db as _db


@pytest.fixture(scope="session")
def app():
    app = create_app("testing")
    with app.app_context():
        yield app


@pytest.fixture(scope="function")
def db(app):
    with app.app_context():
        _db.create_all()
        yield _db
        _db.session.remove()
        _db.drop_all()


@pytest.fixture(scope="function")
def client(app, db):
    return app.test_client()


@pytest.fixture(scope="function")
def auth_client(client, app):
    from app.models.user import User
    import bcrypt

    with app.app_context():
        password_hash = bcrypt.hashpw("Test1234".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        user = User(
            username="testuser",
            email="test@example.com",
            password_hash=password_hash,
            role="user",
            is_active=True,
        )
        _db.session.add(user)
        _db.session.commit()
        user_id = user.id

    from app.security.auth import JWTManager

    with app.app_context():
        access_token = JWTManager.generate_access_token(user_id, "user")

    client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {access_token}"
    return client


@pytest.fixture(scope="function")
def admin_client(client, app):
    from app.models.user import User
    import bcrypt

    with app.app_context():
        password_hash = bcrypt.hashpw("Admin1234".encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        admin = User(
            username="testadmin",
            email="admin@example.com",
            password_hash=password_hash,
            role="super_admin",
            is_active=True,
        )
        _db.session.add(admin)
        _db.session.commit()
        admin_id = admin.id

    from app.security.auth import JWTManager

    with app.app_context():
        access_token = JWTManager.generate_access_token(admin_id, "super_admin")

    client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {access_token}"
    return client
