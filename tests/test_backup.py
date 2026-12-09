import io
import json
import sqlite3
import zipfile
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from helpers import ADMIN_PW, logged_in, make_image, new_person, post, upload

from app.backup import (
    backup_file,
    create_backup,
    list_backups,
    needs_catch_up,
    prune_backups,
    seconds_until_next,
)
from app.config import Settings
from app.main import create_app


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


def settings_of(app) -> Settings:
    return app.state.settings


def test_backup_contains_database_photos_and_no_secret(editor, app):
    pid = new_person(editor, "Maria", "Silva")
    photo = make_image()
    upload(editor, pid, photo, caption="Retrato")

    path = create_backup(settings_of(app))

    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        assert "arvore.db" in names and "backup.json" in names
        assert sum(n.startswith("media/") and not n.startswith("media/thumbs/") for n in names) == 1
        assert any(n.startswith("media/thumbs/") for n in names)
        assert not any("secret" in n for n in names)
        info = json.loads(archive.read("backup.json"))
        assert info["schema_revision"] and info["created"]
        database = archive.read("arvore.db")

    snapshot = tmp_db(path.parent, database)
    assert snapshot.execute("SELECT given_names FROM people").fetchone()[0] == "Maria"
    assert snapshot.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert not list(path.parent.glob("*.part"))


def tmp_db(directory, content: bytes):
    target = directory / "check.sqlite"
    target.write_bytes(content)
    return sqlite3.connect(target)


def test_backup_can_be_restored(editor, app, tmp_path_factory):
    pid = new_person(editor, "Maria", "Silva")
    photo = make_image()
    upload(editor, pid, photo)
    path = create_backup(settings_of(app))

    restored_dir = tmp_path_factory.mktemp("restored")
    with zipfile.ZipFile(path) as archive:
        archive.extractall(restored_dir)
    (restored_dir / "backup.json").unlink()

    restored = create_app(
        Settings(data_dir=restored_dir, secret_key="x", cookie_secure=False,
                 admin_username="admin", admin_password=ADMIN_PW)
    )
    admin = logged_in(restored, "admin", ADMIN_PW)
    assert "Maria Silva" in admin.get("/people").text
    assert admin.get("/media/1/file").content == photo


def test_backup_without_photos_folder(app):
    path = create_backup(settings_of(app))
    with zipfile.ZipFile(path) as archive:
        assert archive.namelist().count("arvore.db") == 1


def test_backups_are_pruned_and_listed_newest_first(app):
    settings = settings_of(app)
    settings.backup_keep = 3
    start = utc(2026, 3, 1, 3, 0, 0)
    for i in range(5):
        create_backup(settings, now=start + timedelta(days=i))
    (settings.backup_dir / "notas.txt").write_text("não é uma cópia")
    (settings.backup_dir / "arvore-malformado.zip").write_bytes(b"x")

    names = [b.name for b in list_backups(settings)]
    assert names == ["arvore-20260305-030000.zip", "arvore-20260304-030000.zip", "arvore-20260303-030000.zip"]
    assert (settings.backup_dir / "notas.txt").exists()
    prune_backups(settings)
    assert len(list_backups(settings)) == 3


def test_two_backups_in_the_same_second_do_not_collide(app):
    settings = settings_of(app)
    moment = utc(2026, 3, 1, 3, 0, 0)
    first = create_backup(settings, now=moment)
    second = create_backup(settings, now=moment)
    assert first != second and first.exists() and second.exists()


def test_backup_file_rejects_bad_names(app):
    settings = settings_of(app)
    create_backup(settings)
    good = list_backups(settings)[0].name
    assert backup_file(settings, good) is not None
    for bad in ("../arvore.db", "arvore-1.zip", "..\\x.zip", "arvore-20260101-000000.zip.part", "nao-existe"):
        assert backup_file(settings, bad) is None
    assert backup_file(settings, "arvore-20200101-000000.zip") is None


def test_seconds_until_next_run():
    # Lisboa no inverno = UTC
    assert seconds_until_next(utc(2026, 1, 10, 1, 0, 0), 3, "Europe/Lisbon") == 2 * 3600
    assert seconds_until_next(utc(2026, 1, 10, 3, 0, 0), 3, "Europe/Lisbon") == 24 * 3600
    assert seconds_until_next(utc(2026, 1, 10, 12, 30, 0), 3, "Europe/Lisbon") == 14.5 * 3600
    # No verão Lisboa está em UTC+1: as 03:00 locais são 02:00 UTC
    assert seconds_until_next(utc(2026, 7, 10, 1, 0, 0), 3, "Europe/Lisbon") == 3600


def test_catch_up_when_no_recent_backup(app):
    settings = settings_of(app)
    now = datetime.now(timezone.utc)
    assert needs_catch_up(settings, now)
    create_backup(settings)
    assert not needs_catch_up(settings, now)
    assert needs_catch_up(settings, now + timedelta(days=2))


def test_admin_can_create_download_and_delete(app):
    admin = logged_in(app, "admin", ADMIN_PW)
    assert "Ainda não há cópias" in admin.get("/admin/backup").text

    assert post(admin, "/admin/backup").status_code == 303
    page = admin.get("/admin/backup").text
    name = list_backups(settings_of(app))[0].name
    assert name in page

    download = admin.get(f"/admin/backup/{name}")
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"
    assert "attachment" in download.headers["content-disposition"]
    assert "arvore.db" in zipfile.ZipFile(io.BytesIO(download.content)).namelist()

    assert admin.get("/admin/backup/..%2Farvore.db").status_code == 404
    assert admin.get("/admin/backup/arvore-1.zip").status_code == 404

    assert post(admin, f"/admin/backup/{name}/delete").status_code == 303
    assert list_backups(settings_of(app)) == []
    assert post(admin, f"/admin/backup/{name}/delete").status_code == 404


def test_only_admin_can_use_backup_pages(editor, viewer, client, app):
    create_backup(settings_of(app))
    name = list_backups(settings_of(app))[0].name
    for user in (editor, viewer):
        assert user.get("/admin/backup").status_code == 403
        assert user.get(f"/admin/backup/{name}").status_code == 403
        assert post(user, "/admin/backup").status_code == 403
        assert post(user, f"/admin/backup/{name}/delete").status_code == 403
    assert client.get("/admin/backup").status_code == 303
    assert client.get(f"/admin/backup/{name}").status_code == 303
    assert len(list_backups(settings_of(app))) == 1


def test_app_starts_and_stops_with_scheduler_enabled(app):
    with TestClient(app) as running:
        assert running.get("/healthz").status_code == 200


def test_scheduler_creates_catch_up_backup_on_startup(app, monkeypatch):
    import asyncio

    from app import backup

    monkeypatch.setattr(backup, "STARTUP_DELAY_SECONDS", 0)
    settings = settings_of(app)

    async def run_briefly():
        try:
            await asyncio.wait_for(backup.backup_loop(settings), timeout=5)
        except asyncio.TimeoutError:
            pass

    asyncio.run(run_briefly())
    assert len(list_backups(settings)) == 1
