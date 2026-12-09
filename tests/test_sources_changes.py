from datetime import datetime

from helpers import new_family, new_person, post
from sqlalchemy import select

from app.models import ChangeLog, Event, Source
from app.web import format_datetime


def log_rows(app):
    with app.state.db.session_factory() as db:
        return db.scalars(select(ChangeLog).order_by(ChangeLog.id)).all()


def add_source(client, **fields):
    data = {"title": "Registo paroquial", "author": "Arquivo Distrital"} | fields
    return post(client, "/sources/new", **data)


# --- Fontes ---------------------------------------------------------------------------------


def test_source_crud_and_permissions(editor, viewer):
    response = add_source(editor, details="Livro 3, fl. 12", url="https://exemplo.pt/registo")
    assert response.status_code == 303
    url = response.headers["location"]

    page = viewer.get(url).text
    assert "Registo paroquial" in page and "https://exemplo.pt/registo" in page
    assert "/edit" not in page and "/delete" not in page
    assert "Registo paroquial" in viewer.get("/sources").text
    assert "Registo paroquial" in viewer.get("/sources", params={"q": "distrital"}).text

    assert viewer.get("/sources/new").status_code == 403
    assert add_source(viewer).status_code == 403
    assert post(viewer, f"{url}/delete").status_code == 403

    assert post(editor, f"{url}/edit", title="Novo título").status_code == 303
    assert "Novo título" in editor.get(url).text
    assert post(editor, f"{url}/delete").status_code == 303
    assert editor.get(url).status_code == 404


def test_source_requires_title_and_safe_url(editor):
    assert add_source(editor, title="").status_code == 400
    for bad in ("javascript:alert(1)", "ftp://x.pt", "https://a b.pt", "exemplo.pt"):
        assert add_source(editor, url=bad).status_code == 400
    assert add_source(editor, url="").status_code == 303


def test_event_cites_source(editor, app):
    pid = new_person(editor, "Maria", "Silva")
    source_url = add_source(editor).headers["location"]
    with app.state.db.session_factory() as db:
        source_id = db.scalar(select(Source.id))

    r = post(editor, f"/people/{pid}/events", type="birth", date="1920", source_id=str(source_id),
             source_detail="fl. 12")
    assert r.status_code == 303
    page = editor.get(f"/people/{pid}").text
    assert "Registo paroquial" in page and "fl. 12" in page
    cited = editor.get(source_url).text
    assert "Maria Silva" in cited and "fl. 12" in cited

    assert post(editor, f"/people/{pid}/events", type="death", source_id="999").status_code == 400

    post(editor, f"{source_url}/delete")
    assert "Registo paroquial" not in editor.get(f"/people/{pid}").text
    with app.state.db.session_factory() as db:
        assert db.scalar(select(Event.id).where(Event.type == "birth")) is not None


# --- Registo de alterações --------------------------------------------------------------------


def test_changes_record_who_and_when(editor, app):
    pid = new_person(editor, "Maria", "Silva")
    post(editor, f"/people/{pid}/events", type="birth", date="1920")
    post(editor, f"/people/{pid}/edit", given_names="Maria José", surname="Silva", sex="F")
    post(editor, f"/people/{pid}/delete")

    rows = log_rows(app)
    actions = [(r.action, r.entity_type) for r in rows]
    assert actions[:3] == [("create", "person"), ("create", "event"), ("update", "person")]
    assert sorted(actions[3:]) == [("delete", "event"), ("delete", "person")]
    assert {r.username for r in rows} == {"editor1"}
    assert all(r.at is not None and r.person_id == pid for r in rows)
    assert rows[2].summary == "Maria José Silva"


def test_noop_edit_is_not_logged(editor, app):
    pid = new_person(editor, "Maria", "Silva")
    before = len(log_rows(app))
    post(editor, f"/people/{pid}/edit", given_names="Maria", surname="Silva", sex="U")
    assert len(log_rows(app)) == before


def test_family_changes_are_logged_without_noise(editor, app):
    father = new_person(editor, "Pai", "Silva")
    child = new_person(editor, "Filho", "Silva")
    before = len(log_rows(app))
    new_family(editor, partner1=str(father), child=str(child))
    kinds = [(r.action, r.entity_type) for r in log_rows(app)[before:]]
    assert sorted(kinds) == [("create", "child"), ("create", "family")]


def test_changes_pages_are_for_editors_only(editor, viewer, client):
    pid = new_person(editor, "Maria", "Silva")
    post(editor, f"/people/{pid}/events", type="birth", date="1920")

    page = editor.get("/changes").text
    assert "editor1" in page and "Maria Silva" in page
    history = editor.get(f"/people/{pid}/history").text
    assert "Nascimento" in history and "editor1" in history

    assert viewer.get("/changes").status_code == 403
    assert viewer.get(f"/people/{pid}/history").status_code == 403
    assert "/history" not in viewer.get(f"/people/{pid}").text
    assert client.get("/changes").status_code == 303
    assert editor.get("/people/999/history").status_code == 404


def test_changes_pagination(editor):
    for i in range(55):
        new_person(editor, f"Pessoa{i}", "Teste")
    first = editor.get("/changes").text
    assert "Seguinte" in first and "Anterior" not in first
    second = editor.get("/changes", params={"page": 2}).text
    assert "Anterior" in second and "Seguinte" not in second


def test_times_are_shown_in_configured_timezone():
    summer = datetime(2026, 7, 1, 12, 0)
    winter = datetime(2026, 1, 1, 12, 0)
    assert format_datetime(summer, "Europe/Lisbon") == "2026-07-01 13:00"
    assert format_datetime(winter, "Europe/Lisbon") == "2026-01-01 12:00"
    assert format_datetime(summer, "Nao/Existe") == "2026-07-01 12:00"
    assert format_datetime(None, "Europe/Lisbon") == ""
