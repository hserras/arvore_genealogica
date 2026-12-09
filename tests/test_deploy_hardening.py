import pytest
from helpers import ADMIN_PW

from app.config import EXAMPLE_ADMIN_PASSWORD, Settings
from app.main import create_app


def make_app(tmp_path, **overrides):
    options = {"admin_username": "admin", "admin_password": ADMIN_PW, "cookie_secure": False} | overrides
    return create_app(Settings(data_dir=tmp_path, secret_key="x", **options))


@pytest.mark.parametrize("password", [EXAMPLE_ADMIN_PASSWORD, "curta1", "soletrasmuitolongas"])
def test_first_admin_requires_a_real_password(tmp_path, password):
    with pytest.raises(RuntimeError, match="ADMIN_PASSWORD"):
        make_app(tmp_path, admin_password=password)


def test_weak_admin_password_is_ignored_once_users_exist(tmp_path):
    make_app(tmp_path)
    make_app(tmp_path, admin_password=EXAMPLE_ADMIN_PASSWORD)


def test_unwritable_data_folder_gives_a_clear_error(tmp_path, monkeypatch):
    def deny(*_args, **_kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr("tempfile.NamedTemporaryFile", deny)
    with pytest.raises(RuntimeError, match="não é gravável.*PUID"):
        make_app(tmp_path)


def test_hsts_only_with_secure_cookies(tmp_path):
    from fastapi.testclient import TestClient

    secure = TestClient(make_app(tmp_path / "a", cookie_secure=True), base_url="https://testserver")
    assert "max-age" in secure.get("/healthz").headers["strict-transport-security"]
    insecure = TestClient(make_app(tmp_path / "b", cookie_secure=False))
    assert "strict-transport-security" not in insecure.get("/healthz").headers


def test_login_warns_when_secure_cookies_are_used_over_http(tmp_path):
    from fastapi.testclient import TestClient

    app = make_app(tmp_path, cookie_secure=True)
    over_http = TestClient(app).get("/login").text
    over_https = TestClient(app, base_url="https://testserver").get("/login").text
    assert "COOKIE_SECURE=false" in over_http
    assert "COOKIE_SECURE=false" not in over_https
    assert "COOKIE_SECURE=false" not in TestClient(make_app(tmp_path / "x")).get("/login").text
