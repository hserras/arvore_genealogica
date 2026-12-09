import io

import pytest
from fastapi.testclient import TestClient
from helpers import ADMIN_PW, create_user, logged_in, make_image, new_person, post, upload
from PIL import Image
from sqlalchemy import select

from app.config import Settings
from app.main import create_app
from app.models import Media


def media_rows(app):
    with app.state.db.session_factory() as db:
        return db.scalars(select(Media)).all()


def test_upload_jpeg_and_serve_files(editor, viewer, app, client):
    pid = new_person(editor)
    original = make_image("JPEG", (1600, 1200))
    assert upload(editor, pid, original, caption="Casamento").status_code == 303

    [media] = media_rows(app)
    assert (media.mime, media.width, media.height, media.caption) == ("image/jpeg", 1600, 1200, "Casamento")

    page = viewer.get(f"/people/{pid}").text
    assert f"/media/{media.id}/thumb" in page

    full = viewer.get(f"/media/{media.id}/file")
    assert full.status_code == 200 and full.content == original
    assert full.headers["content-type"] == "image/jpeg"
    thumb = viewer.get(f"/media/{media.id}/thumb")
    assert thumb.status_code == 200
    assert max(Image.open(io.BytesIO(thumb.content)).size) <= 480

    assert client.get(f"/media/{media.id}/file").status_code == 303
    assert client.get(f"/media/{media.id}/thumb").status_code == 303
    assert viewer.get("/media/999/file").status_code == 404


def test_upload_webp(editor, app):
    pid = new_person(editor)
    assert upload(editor, pid, make_image("WEBP"), name="foto.webp").status_code == 303
    assert media_rows(app)[0].mime == "image/webp"


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(make_image("PNG"), id="png-disfarçado-de-jpg"),
        pytest.param(make_image("GIF"), id="gif"),
        pytest.param(b"isto nao e uma imagem", id="texto"),
        pytest.param(b"", id="vazio"),
        pytest.param(make_image("JPEG")[:200], id="jpeg-truncado"),
    ],
)
def test_upload_rejects_invalid_files(editor, app, data):
    pid = new_person(editor)
    assert upload(editor, pid, data, name="foto.jpg").status_code == 303
    assert media_rows(app) == []
    assert "Ficheiro inválido" in editor.get(f"/people/{pid}").text


def test_upload_size_limits(tmp_path):
    app = create_app(
        Settings(
            data_dir=tmp_path, secret_key="x", cookie_secure=False,
            admin_username="admin", admin_password=ADMIN_PW, max_upload_mb=1,
        )
    )
    create_user(logged_in(app, "admin", ADMIN_PW), "editor1", "editor")
    editor = logged_in(app, "editor1", "viewer-pass-123")
    pid = new_person(editor)
    jpeg = make_image("JPEG")

    assert upload(editor, pid, jpeg + b"\0" * (1200 * 1024)).status_code == 303
    assert media_rows(app) == []
    assert "demasiado grande" in editor.get(f"/people/{pid}").text

    assert upload(editor, pid, jpeg + b"\0" * (3 * 1024 * 1024)).status_code == 413
    assert media_rows(app) == []


def test_viewer_cannot_upload_or_modify(viewer, editor, app):
    pid = new_person(editor)
    upload(editor, pid, make_image())
    [media] = media_rows(app)
    assert upload(viewer, pid, make_image()).status_code == 403
    assert post(viewer, f"/media/{media.id}/update", caption="x").status_code == 403
    assert post(viewer, f"/media/{media.id}/delete").status_code == 403
    assert post(viewer, f"/media/{media.id}/people", person_id=str(pid)).status_code == 403
    assert viewer.get(f"/media/{media.id}").status_code == 200
    assert len(media_rows(app)) == 1


def test_tagging_caption_and_delete(editor, app):
    maria = new_person(editor, "Maria", "Silva")
    rui = new_person(editor, "Rui", "Costa")
    upload(editor, maria, make_image())
    [media] = media_rows(app)

    assert post(editor, f"/media/{media.id}/people", person_id=str(rui)).status_code == 303
    page = editor.get(f"/media/{media.id}").text
    assert "Maria Silva" in page and "Rui Costa" in page
    assert f"/media/{media.id}" in editor.get(f"/people/{rui}").text

    post(editor, f"/media/{media.id}/people/{maria}/remove")
    assert f'href="/people/{maria}"' not in editor.get(f"/media/{media.id}").text

    post(editor, f"/media/{media.id}/update", caption="Nova legenda")
    assert "Nova legenda" in editor.get(f"/media/{media.id}").text

    media_dir = app.state.settings.media_dir
    stored = media.stored_name
    assert (media_dir / stored).is_file()
    assert post(editor, f"/media/{media.id}/delete").status_code == 303
    assert media_rows(app) == []
    assert not (media_dir / stored).exists()
    assert not list((media_dir / "thumbs").glob("*"))


def test_deleting_person_keeps_photo(editor, app):
    pid = new_person(editor)
    upload(editor, pid, make_image())
    post(editor, f"/people/{pid}/delete")
    assert len(media_rows(app)) == 1


def test_stored_name_is_not_user_controlled(editor, app):
    pid = new_person(editor)
    upload(editor, pid, make_image(), name="../../evil.jpg")
    [media] = media_rows(app)
    assert media.original_name == "evil.jpg"
    assert "/" not in media.stored_name and ".." not in media.stored_name
