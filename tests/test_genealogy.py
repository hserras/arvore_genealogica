from helpers import new_family, new_person, post
from sqlalchemy import select

from app.models import Event, Family, FamilyChild, Person


def add_event(client, person_id: int, **fields):
    return post(client, f"/people/{person_id}/events", **fields)


def test_anonymous_is_redirected(client):
    assert client.get("/people").status_code == 303


def test_viewer_can_read_but_not_write(viewer, editor):
    pid = new_person(editor)
    fid = new_family(editor, partner1=str(pid))
    family_page = viewer.get(f"/families/{fid}")
    assert family_page.status_code == 200
    assert "/delete" not in family_page.text and "/children" not in family_page.text
    assert viewer.get("/people").status_code == 200
    detail = viewer.get(f"/people/{pid}")
    assert detail.status_code == 200
    assert "/edit" not in detail.text
    assert "events/new" not in detail.text

    assert viewer.get("/people/new").status_code == 403
    assert viewer.get(f"/people/{pid}/edit").status_code == 403
    assert post(viewer, "/people/new", given_names="X").status_code == 403
    assert post(viewer, f"/people/{pid}/delete").status_code == 403
    assert add_event(viewer, pid, type="birth").status_code == 403
    assert viewer.get("/families/new").status_code == 403
    assert post(viewer, "/families/new", partner1=str(pid)).status_code == 403


def test_person_requires_a_name_and_valid_sex(editor):
    assert post(editor, "/people/new", given_names="", surname="").status_code == 400
    assert post(editor, "/people/new", given_names="Ana", sex="Z").status_code == 400


def test_search_ignores_accents_and_case(editor):
    pid = new_person(editor, "João", "Conceição")
    new_person(editor, "Maria", "Silva")
    for query in ("joao", "CONCEICAO", "joão conceição", "conceicao joao"):
        found = editor.get("/people", params={"q": query}).text
        assert "João Conceição" in found and "Maria Silva" not in found

    post(editor, f"/people/{pid}/edit", given_names="Zé", surname="Conceição", sex="M")
    assert "Zé Conceição" not in editor.get("/people", params={"q": "joao"}).text
    assert "Zé Conceição" in editor.get("/people", params={"q": "ze"}).text


def test_person_edit_and_search(editor):
    pid = new_person(editor, "João", "Serras", nickname="Joãozinho")
    new_person(editor, "Maria", "Silva")
    assert post(editor, f"/people/{pid}/edit", given_names="João Pedro", surname="Serras", sex="M").status_code == 303

    found = editor.get("/people", params={"q": "pedro serras"}).text
    assert "João Pedro Serras" in found and "Maria Silva" not in found
    assert "Maria Silva" in editor.get("/people", params={"q": "silva"}).text
    wildcard = editor.get("/people", params={"q": "%"}).text
    assert "Maria Silva" not in wildcard and "João Pedro Serras" not in wildcard


def test_event_with_partial_date_and_place(editor):
    pid = new_person(editor)
    r = add_event(editor, pid, type="birth", date="c. 13/05/1920", place="Lisboa, Portugal")
    assert r.status_code == 303
    page = editor.get(f"/people/{pid}").text
    assert "c. 13/05/1920" in page and "Lisboa, Portugal" in page and "1920–" in page

    editor.get("/lang/en")
    assert "Birth" in editor.get(f"/people/{pid}").text


def test_event_edit_and_delete(editor, app):
    pid = new_person(editor)
    add_event(editor, pid, type="birth", date="1920")
    with app.state.db.session_factory() as db:
        event_id = db.scalar(select(Event.id))

    assert post(editor, f"/events/{event_id}/edit", type="death", date="05/1990").status_code == 303
    assert "05/1990" in editor.get(f"/events/{event_id}/edit").text
    assert post(editor, f"/events/{event_id}/delete").status_code == 303
    with app.state.db.session_factory() as db:
        assert db.scalar(select(Event.id)) is None


def test_invalid_event_is_rejected(editor):
    pid = new_person(editor)
    assert add_event(editor, pid, type="birth", date="31/02/1920").status_code == 400
    assert add_event(editor, pid, type="nonsense").status_code == 400
    assert add_event(editor, pid, type="marriage").status_code == 400


def test_family_with_partners_and_child(editor):
    father = new_person(editor, "José", "Silva", sex="M")
    mother = new_person(editor, "Ana", "Silva", sex="F")
    child = new_person(editor, "Rui", "Silva", sex="M")

    fid = new_family(
        editor, partner1=str(father), partner2=str(mother), union_type="married", child=str(child)
    )
    assert post(editor, f"/families/{fid}/events", type="marriage", date="1950").status_code == 303

    page = editor.get(f"/people/{child}").text
    assert "José Silva" in page and "Ana Silva" in page
    assert "José Silva" in editor.get(f"/families/{fid}").text
    father_page = editor.get(f"/people/{father}").text
    assert "Ana Silva" in father_page and "Rui Silva" in father_page and "1950" in father_page


def test_family_rejects_same_partner_and_missing_partner(editor):
    pid = new_person(editor)
    assert post(editor, "/families/new", partner1=str(pid), partner2=str(pid)).status_code == 400
    assert post(editor, "/families/new").status_code == 400


def test_cannot_create_ancestor_cycle(editor, app):
    grandparent = new_person(editor, "Avô", "Silva")
    parent = new_person(editor, "Pai", "Silva")
    child = new_person(editor, "Filho", "Silva")
    new_family(editor, partner1=str(grandparent), child=str(parent))
    fid = new_family(editor, partner1=str(parent), child=str(child))

    # O avô não pode passar a ser filho do seu neto (nem do seu filho)
    assert post(editor, "/families/new", partner1=str(child), child=str(grandparent)).status_code == 400
    assert post(editor, f"/families/{fid}/children", person_id=str(grandparent)).status_code == 303
    with app.state.db.session_factory() as db:
        assert db.get(FamilyChild, (fid, grandparent)) is None


def test_add_and_remove_child(editor, app):
    parent = new_person(editor, "Pai", "Silva")
    child = new_person(editor, "Filho", "Silva")
    fid = new_family(editor, partner1=str(parent))

    post(editor, f"/families/{fid}/children", person_id=str(child), relation="adopted")
    with app.state.db.session_factory() as db:
        assert db.get(FamilyChild, (fid, child)).relation == "adopted"

    post(editor, f"/families/{fid}/children/{child}/remove")
    with app.state.db.session_factory() as db:
        assert db.get(FamilyChild, (fid, child)) is None


def test_deleting_person_cleans_up(editor, app):
    parent = new_person(editor, "Pai", "Silva")
    child = new_person(editor, "Filho", "Silva")
    fid = new_family(editor, partner1=str(parent), child=str(child))
    add_event(editor, parent, type="birth", date="1920")

    assert post(editor, f"/people/{parent}/delete").status_code == 303
    with app.state.db.session_factory() as db:
        assert db.get(Person, parent) is None
        assert db.scalar(select(Event.id)) is None
        family = db.get(Family, fid)
        assert family is not None and family.partner1_id is None
        assert db.get(FamilyChild, (fid, child)) is not None
    assert editor.get(f"/families/{fid}").status_code == 200

    assert post(editor, f"/families/{fid}/delete").status_code == 303
    with app.state.db.session_factory() as db:
        assert db.get(Person, child) is not None


def test_unknown_person_is_404(editor):
    assert editor.get("/people/999").status_code == 404
    assert editor.get("/families/999").status_code == 404
