import pytest
from fastapi.testclient import TestClient
from helpers import ADMIN_PW, create_user, logged_in

from app.config import Settings
from app.main import create_app


@pytest.fixture
def app(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        secret_key="test-secret",
        cookie_secure=False,
        admin_username="admin",
        admin_password=ADMIN_PW,
    )
    return create_app(settings)


@pytest.fixture
def client(app):
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def editor(app):
    create_user(logged_in(app, "admin", ADMIN_PW), "editor1", "editor")
    return logged_in(app, "editor1", "viewer-pass-123")


@pytest.fixture
def viewer(app):
    create_user(logged_in(app, "admin", ADMIN_PW), "reader", "viewer")
    return logged_in(app, "reader", "viewer-pass-123")
