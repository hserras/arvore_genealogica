import io
import re

from fastapi.testclient import TestClient
from PIL import Image

ADMIN_PW = "admin-pass-123"
USER_PW = "viewer-pass-123"


def csrf(client: TestClient, path: str = "/login") -> str:
    html = client.get(path).text
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


def login(client: TestClient, username: str, password: str):
    return client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": csrf(client)},
    )


def create_user(admin: TestClient, username: str, role: str, password: str = USER_PW):
    return admin.post(
        "/admin/users",
        data={
            "username": username,
            "role": role,
            "password": password,
            "csrf_token": csrf(admin, "/admin/users"),
        },
    )


def logged_in(app, username: str, password: str) -> TestClient:
    client = TestClient(app, follow_redirects=False)
    assert login(client, username, password).status_code == 303
    return client


def post(client: TestClient, path: str, /, **data):
    """POST com token CSRF obtido da página inicial."""
    data["csrf_token"] = csrf(client, "/")
    return client.post(path, data=data)


def new_person(client: TestClient, given_names: str = "Maria", surname: str = "Silva", **extra) -> int:
    response = post(client, "/people/new", given_names=given_names, surname=surname, **extra)
    assert response.status_code == 303, response.text
    return int(response.headers["location"].rsplit("/", 1)[1])


def new_family(client: TestClient, **fields) -> int:
    response = post(client, "/families/new", **fields)
    assert response.status_code == 303, response.text
    return int(response.headers["location"].rsplit("/", 1)[1])


def make_image(fmt: str = "JPEG", size=(800, 600), color=(30, 120, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, fmt)
    return buffer.getvalue()


def upload(client: TestClient, person_id: int, data: bytes, name: str = "foto.jpg", caption: str = ""):
    return client.post(
        f"/people/{person_id}/media",
        data={"csrf_token": csrf(client, "/"), "caption": caption},
        files={"file": (name, data, "application/octet-stream")},
    )
