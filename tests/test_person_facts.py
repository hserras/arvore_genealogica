from datetime import date

from helpers import csrf, new_family, new_person, post
from sqlalchemy import select

from app.facts import age_of
from app.models import ChangeLog, Event, Person, Place


def events_of(app, person_id, kind=None):
    with app.state.db.session_factory() as db:
        stmt = select(Event).where(Event.person_id == person_id)
        if kind:
            stmt = stmt.where(Event.type == kind)
        events = db.scalars(stmt.order_by(Event.id)).all()
        for event in events:
            event.place  # carrega antes de fechar a sessão
        return events


def person_of(app, person_id):
    with app.state.db.session_factory() as db:
        return db.get(Person, person_id)


FULL = {
    "life_status": "deceased",
    "birth_date": "13/05/1920",
    "birth_place": "Lisboa, Portugal",
    "death_date": "12/05/1990",
    "death_place": "Porto, Portugal",
    "death_cause": "Doença cardíaca",
    "burial_date": "15/05/1990",
    "burial_place": "Cemitério de Agramonte",
    "occupation": "Professora",
}


def test_form_fields_become_events_and_show_on_the_profile(editor, app):
    pid = new_person(editor, "Maria", "Silva", sex="F", **FULL)

    birth = events_of(app, pid, "birth")[0]
    assert (birth.date1, birth.place.name) == ("1920-05-13", "Lisboa, Portugal")
    death = events_of(app, pid, "death")[0]
    assert (death.date1, death.place.name, death.description) == ("1990-05-12", "Porto, Portugal", "Doença cardíaca")
    assert events_of(app, pid, "burial")[0].place.name == "Cemitério de Agramonte"
    assert events_of(app, pid, "occupation")[0].description == "Professora"
    assert person_of(app, pid).life_status == "deceased"

    page = editor.get(f"/people/{pid}").text
    for text in ("13/05/1920", "Lisboa, Portugal", "12/05/1990", "Doença cardíaca", "Professora", "Falecido/a", "69 anos"):
        assert text in page
    assert "1920–1990" in page


def test_edit_form_is_prefilled_and_round_trips(editor, app):
    pid = new_person(editor, "Maria", "Silva", **FULL)
    page = editor.get(f"/people/{pid}/edit").text
    for value in ("13/05/1920", "Lisboa, Portugal", "12/05/1990", "Doença cardíaca", "Professora"):
        assert f'value="{value}"' in page
    assert '<option value="deceased" selected>' in page

    # Gravar de novo o formulário tal como veio não cria eventos repetidos nem muda nada
    before = {e.id for e in events_of(app, pid)}
    assert post(editor, f"/people/{pid}/edit", given_names="Maria", surname="Silva", **FULL).status_code == 303
    assert {e.id for e in events_of(app, pid)} == before


def test_same_place_is_stored_once(editor, app):
    new_person(editor, "A", "B", birth_place="Lisboa", death_place="Lisboa", life_status="deceased")
    with app.state.db.session_factory() as db:
        assert db.scalars(select(Place.name)).all() == ["Lisboa"]


def test_clearing_a_field_removes_empty_events_but_keeps_cited_ones(editor, app):
    pid = new_person(editor, "Maria", "Silva", birth_date="1920", burial_place="Porto")
    source = post(editor, "/sources/new", title="Registo").headers["location"]
    birth = events_of(app, pid, "birth")[0]
    post(editor, f"/events/{birth.id}/edit", type="birth", date="1920", source_id=source.rsplit("/", 1)[1])

    post(editor, f"/people/{pid}/edit", given_names="Maria", surname="Silva", birth_date="", birth_place="",
         burial_place="")
    assert events_of(app, pid, "burial") == []  # ficou sem nada
    kept = events_of(app, pid, "birth")  # tem fonte: não se apaga, só perde a data
    assert len(kept) == 1 and kept[0].date1 is None and kept[0].source_id is not None


def test_fields_that_are_not_sent_leave_events_untouched(editor, app):
    pid = new_person(editor, "Maria", "Silva", **FULL)
    assert post(editor, f"/people/{pid}/edit", given_names="Maria José", surname="Silva").status_code == 303
    assert events_of(app, pid, "birth")[0].date1 == "1920-05-13"
    assert events_of(app, pid, "death")[0].description == "Doença cardíaca"
    assert person_of(app, pid).life_status == "deceased"


def test_invalid_input_is_rejected_without_saving(editor, app):
    assert post(editor, "/people/new", given_names="A", birth_date="31/02/1920").status_code == 400
    assert "Data de nascimento inválida" in post(editor, "/people/new", given_names="A", birth_date="x").text
    assert "Data de falecimento inválida" in post(editor, "/people/new", given_names="A", death_date="x").text
    assert "Data da sepultura inválida" in post(editor, "/people/new", given_names="A", burial_date="x").text
    assert post(editor, "/people/new", given_names="A", life_status="zombie").status_code == 400
    living = post(editor, "/people/new", given_names="A", life_status="living", death_date="1990")
    assert living.status_code == 400 and "marcou a pessoa como viva" in living.text
    with app.state.db.session_factory() as db:
        assert db.scalars(select(Person.id)).all() == []


def test_error_keeps_what_the_user_typed(editor):
    page = post(editor, "/people/new", given_names="Ana", birth_date="x", birth_place="Faro").text
    assert 'value="x"' in page and 'value="Faro"' in page and 'value="Ana"' in page


def test_death_data_marks_the_person_deceased(editor, app):
    pid = new_person(editor, "A", "B", life_status="unknown", death_place="Faro")
    assert person_of(app, pid).life_status == "deceased"


def test_adding_a_death_event_marks_the_person_deceased(editor, app):
    pid = new_person(editor, "A", "B", life_status="living")
    assert post(editor, f"/people/{pid}/events", type="death", date="1999").status_code == 303
    assert person_of(app, pid).life_status == "deceased"


def test_new_event_types_are_accepted(editor):
    pid = new_person(editor, "A", "B")
    for kind in ("religion", "nationality", "military", "confirmation"):
        assert post(editor, f"/people/{pid}/events", type=kind, description="x").status_code == 303
    family = new_family(editor, partner1=str(pid))
    assert post(editor, f"/families/{family}/events", type="separation", date="2000").status_code == 303
    page = editor.get(f"/people/{pid}").text
    assert "Religião" in page and "Nacionalidade" in page and "Serviço militar" in page


def test_life_years_for_unknown_death_year(editor):
    pid = new_person(editor, "A", "B", birth_date="1920", life_status="deceased")
    assert "1920–?" in editor.get(f"/people/{pid}").text
    other = new_person(editor, "C", "D", birth_date="1950", life_status="living")
    assert "1950–" in editor.get(f"/people/{other}").text and "1950–?" not in editor.get(f"/people/{other}").text


def test_changes_are_logged_for_form_events(editor, app):
    pid = new_person(editor, "Maria", "Silva", birth_date="1920", death_date="1990")
    with app.state.db.session_factory() as db:
        logged = db.scalars(select(ChangeLog.entity_type).where(ChangeLog.person_id == pid)).all()
    assert sorted(logged) == ["event", "event", "person"]


def person_with(status, birth=None, death=None, qual=None):
    person = Person(life_status=status, events=[])
    if birth:
        person.events.append(Event(type="birth", date1=birth, date_qual=qual))
    if death:
        person.events.append(Event(type="death", date1=death))
    return person


def test_age_calculation():
    today = date(2026, 12, 9)
    assert age_of(person_with("living", "1950-06-15"), today) == (76, True)
    assert age_of(person_with("living", "1950-12-10"), today) == (75, True)  # ainda não fez anos
    assert age_of(person_with("living", "1950-12-09"), today) == (76, True)
    assert age_of(person_with("deceased", "1920-05-13", "1990-05-12"), today) == (69, True)
    assert age_of(person_with("deceased", "1920-05-13", "1990-05-13"), today) == (70, True)
    assert age_of(person_with("living", "1950"), today) == (76, False)  # só o ano: aproximada
    assert age_of(person_with("living", "1950-06-15", qual="about"), today) == (76, False)
    assert age_of(person_with("deceased", "1920", "1990-05-12"), today) == (70, False)


def test_age_is_not_guessed_without_enough_information():
    today = date(2026, 12, 9)
    assert age_of(person_with("unknown", "1950-06-15"), today) is None
    assert age_of(person_with("deceased", "1920-05-13"), today) is None
    assert age_of(person_with("living", None), today) is None
    assert age_of(person_with("deceased", "1990-05-13", "1920-05-12"), today) is None


def test_panel_is_a_fragment_with_details_and_relatives(editor, viewer, client, app):
    father = new_person(editor, "José", "Silva", sex="M")
    pid = new_person(editor, "Maria", "Silva", sex="F", **FULL)
    child = new_person(editor, "Rui", "Silva")
    new_family(editor, partner1=str(father), child=str(pid))
    new_family(editor, partner1=str(pid), child=str(child))

    fragment = viewer.get(f"/people/{pid}/panel")
    assert fragment.status_code == 200
    text = fragment.text
    assert "<html" not in text and "<body" not in text  # fragmento, não página
    for expected in ("Maria Silva", "Lisboa, Portugal", "Doença cardíaca", "José Silva", "Rui Silva"):
        assert expected in text
    assert f'data-person-link="{father}"' in text and f'data-person-link="{child}"' in text
    assert "data-panel-form" not in text and "data-panel-edit" not in text  # visualizador não edita

    editing = editor.get(f"/people/{pid}/panel").text
    assert "data-panel-form" in editing and "data-panel-edit" in editing
    assert 'name="birth_date" value="13/05/1920"' in editing
    assert "data-panel-view hidden" not in editing  # por defeito mostra os dados, não o formulário
    assert "data-panel-form hidden" in editing
    assert "data-panel-view hidden" in editor.get(f"/people/{pid}/panel", params={"edit": "1"}).text

    assert client.get(f"/people/{pid}/panel").status_code == 303
    assert viewer.get("/people/999/panel").status_code == 404


def test_panel_saves_changes_and_reports_errors(editor, viewer, app):
    pid = new_person(editor, "Maria", "Silva", birth_date="1920")
    saved = post(editor, f"/people/{pid}/panel", given_names="Maria José", surname="Silva", sex="F",
                 life_status="living", birth_date="1921", birth_place="Faro")
    assert saved.status_code == 200 and "Pessoa atualizada" in saved.text and "Maria José Silva" in saved.text
    assert events_of(app, pid, "birth")[0].date1 == "1921"
    assert person_of(app, pid).life_status == "living"

    failed = post(editor, f"/people/{pid}/panel", given_names="Maria", surname="Silva", birth_date="lixo")
    assert failed.status_code == 400 and "Data de nascimento inválida" in failed.text
    assert "data-panel-form hidden" not in failed.text  # o formulário continua aberto
    assert events_of(app, pid, "birth")[0].date1 == "1921"

    assert post(viewer, f"/people/{pid}/panel", given_names="X").status_code == 403


def test_tree_pages_have_the_side_panel_and_clickable_boxes(editor, viewer):
    pid = new_person(editor, "Maria", "Silva")
    for page in (editor.get("/tree").text, viewer.get(f"/people/{pid}/tree").text):
        assert 'data-tree-layout' in page and 'id="side-panel"' in page
        assert f'data-person="{pid}"' in page
        assert 'class="wide"' in page
        assert "data-tree-center" in page  # botão para centrar a vista


def test_person_tree_marks_the_focus_person_so_the_view_can_centre_on_it(editor):
    pid = new_person(editor, "Maria", "Silva")
    assert 'class="node sex-U root"' in editor.get(f"/people/{pid}/tree").text
    assert 'class="node sex-U root"' not in editor.get("/tree").text
