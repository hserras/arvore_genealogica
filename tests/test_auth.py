from fastapi.testclient import TestClient
from helpers import ADMIN_PW, create_user, csrf, login


def test_healthz_is_public(client):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_anonymous_is_redirected_to_login(client):
    r = client.get("/")
    assert r.status_code == 303
    assert r.headers["location"].startswith("/login")


def test_login_success_and_logout(client):
    assert login(client, "admin", ADMIN_PW).status_code == 303
    assert client.get("/").status_code == 200
    client.post("/logout", data={"csrf_token": csrf(client, "/")})
    assert client.get("/").status_code == 303


def test_login_wrong_password(client):
    assert login(client, "admin", "wrong-password").status_code == 401


def test_login_requires_csrf(client):
    client.get("/login")
    r = client.post("/login", data={"username": "admin", "password": ADMIN_PW, "csrf_token": "x"})
    assert r.status_code == 403


def test_open_redirect_is_blocked(client):
    r = client.post(
        "/login",
        data={"username": "admin", "password": ADMIN_PW, "csrf_token": csrf(client), "next": "//evil.com"},
    )
    assert r.headers["location"] == "/"


def test_account_locks_after_repeated_failures(client):
    for _ in range(5):
        login(client, "admin", "wrong-password")
    assert login(client, "admin", ADMIN_PW).status_code == 401


def test_viewer_cannot_manage_users(client):
    login(client, "admin", ADMIN_PW)
    assert create_user(client, "reader", "viewer").status_code == 303
    client.post("/logout", data={"csrf_token": csrf(client, "/")})

    assert login(client, "reader", "viewer-pass-123").status_code == 303
    assert client.get("/").status_code == 200
    assert client.get("/admin/users").status_code == 403


def test_admin_cannot_delete_self(client):
    login(client, "admin", ADMIN_PW)
    r = client.post("/admin/users/1/delete", data={"csrf_token": csrf(client, "/admin/users")})
    assert r.status_code == 303
    assert client.get("/admin/users").status_code == 200


def test_weak_password_rejected_on_create(client):
    login(client, "admin", ADMIN_PW)
    assert create_user(client, "weak", "viewer", password="short").status_code == 400
    assert create_user(client, "weak", "viewer", password="onlyletterslong").status_code == 400


def test_password_reset_invalidates_other_sessions(client, tmp_path):
    login(client, "admin", ADMIN_PW)
    create_user(client, "reader", "viewer")

    other = TestClient(client.app, follow_redirects=False)
    assert login(other, "reader", "viewer-pass-123").status_code == 303
    assert other.get("/").status_code == 200

    uid = 2
    client.post(
        f"/admin/users/{uid}/password",
        data={"new_password": "brand-new-pass-1", "csrf_token": csrf(client, "/admin/users")},
    )
    assert other.get("/").status_code == 303


def test_language_switch(client):
    login(client, "admin", ADMIN_PW)
    client.get("/lang/en")
    assert "Welcome" in client.get("/").text
    client.get("/lang/pt")
    assert "Bem-vindo" in client.get("/").text


def test_language_switch_keeps_query_string(client):
    login(client, "admin", ADMIN_PW)
    page = client.get("/people", params={"q": "ana"}).text
    assert "/lang/en?next=/people%3Fq%3Dana" in page
    response = client.get("/lang/en", params={"next": "/people?q=ana"})
    assert response.headers["location"] == "/people?q=ana"
