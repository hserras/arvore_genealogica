import io
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from helpers import ADMIN_PW, csrf, logged_in, new_family, new_person, post
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app import gedcom
from app.backup import list_backups
from app.config import Settings
from app.main import create_app
from app.models import ChangeLog, Event, Family, FamilyChild, Person, Place, Source

SAMPLE = """0 HEAD
1 GEDC
2 VERS 5.5.1
1 CHAR UTF-8
0 @I1@ INDI
1 NAME José Maria /Conceição/
2 NICK Zé
1 SEX M
1 BIRT
2 DATE 12 MAR 1890
2 PLAC Lisboa, Portugal
2 SOUR @S1@
3 PAGE fl. 12
1 DEAT
2 DATE ABT 1965
2 PLAC Porto
2 CAUS Pneumonia
1 OCCU Lavrador
1 NOTE Primeira linha
2 CONT Segunda linha
1 OBJE
2 FILE foto.jpg
1 FAMS @F1@
0 @I2@ INDI
1 NAME Ana /Ferreira/
1 NAME Ana /Reis/
2 TYPE maiden
1 SEX F
1 BIRT
2 DATE BET 1893 AND 1896
1 DEAT Y
1 FAMS @F1@
0 @I3@ INDI
1 NAME António /Conceição/
1 SEX M
1 BIRT
2 DATE 13 MAY 1920
1 FAMC @F1@
1 FAMS @F2@
0 @I4@ INDI
1 NAME Rui /Silva/
1 SEX M
1 FAMC @F2@
2 PEDI adopted
0 @I5@ INDI
1 NAME Joana /Conceição/
1 SEX F
1 BIRT
2 DATE 1925
1 FAMC @F1@
2 PEDI foster
0 @I6@ INDI
1 NAME Maria /Santos/
1 SEX F
1 FAMS @F2@
0 @F1@ FAM
1 HUSB @I1@
1 WIFE @I2@
1 CHIL @I3@
1 CHIL @I5@
1 MARR
2 DATE 3 JUN 1918
2 PLAC Lisboa
0 @F2@ FAM
1 HUSB @I3@
1 WIFE @I6@
1 CHIL @I4@
0 @S1@ SOUR
1 TITL Registo de batismo
1 AUTH Arquivo Distrital
1 PUBL Livro 3
0 TRLR
"""


def admin_of(app):
    return logged_in(app, "admin", ADMIN_PW)


def upload_preview(admin, name, data, skip=True):
    payload = {"csrf_token": csrf(admin, "/admin/data")}
    if skip:
        payload["skip_duplicates"] = "1"
    return admin.post(
        "/admin/data/preview", data=payload, files={"file": (name, data, "application/octet-stream")}
    )


def token_of(response):
    return re.search(r'name="token" value="([a-f0-9]{32})"', response.text).group(1)


def do_import(admin, name, data, skip=True):
    preview = upload_preview(admin, name, data, skip)
    assert preview.status_code == 200, preview.text
    payload = {"csrf_token": csrf(admin, "/admin/data"), "token": token_of(preview)}
    if skip:
        payload["skip_duplicates"] = "1"
    return admin.post("/admin/data/import", data=payload)


def count(app, model):
    with app.state.db.session_factory() as db:
        return db.scalar(select(func.count()).select_from(model))


def snapshot(app):
    """Conteúdo da base de dados sem IDs, para comparar duas bases."""
    with app.state.db.session_factory() as db:
        def event_row(e):
            return (e.type, e.date_qual, e.date1, e.date2, e.place.name if e.place else "", e.description,
                    e.notes, e.source.title if e.source else "", e.source_detail)

        people = db.scalars(select(Person).options(selectinload(Person.events))).all()
        by_id = {p.id: p.display_name for p in people}
        people_rows = sorted(
            (p.display_name, p.sex, p.life_status, p.birth_surname, p.nickname, p.notes,
             tuple(sorted(event_row(e) for e in p.events)))
            for p in people
        )
        families = db.scalars(
            select(Family).options(selectinload(Family.children), selectinload(Family.events))
        ).all()
        family_rows = sorted(
            (
                tuple(sorted(x.display_name for x in (f.partner1, f.partner2) if x)),
                f.union_type,
                tuple(sorted((by_id[c.person_id], c.relation) for c in f.children)),
                tuple(sorted(event_row(e) for e in f.events)),
            )
            for f in families
        )
        sources = sorted((s.title, s.author, s.details, s.url, s.notes) for s in db.scalars(select(Source)))
        return people_rows, family_rows, sources


# --- Datas e leitura -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1920", (None, "1920", None)),
        ("MAY 1920", (None, "1920-05", None)),
        ("13 MAY 1920", (None, "1920-05-13", None)),
        ("ABT 1920", ("about", "1920", None)),
        ("EST 1920", ("about", "1920", None)),
        ("BEF 5 JAN 1920", ("before", "1920-01-05", None)),
        ("AFT 1920", ("after", "1920", None)),
        ("BET 1900 AND MAR 1910", ("between", "1900", "1910-03")),
        ("FROM 1900 TO 1910", ("between", "1900", "1910")),
        ("1920/21", (None, "1920", None)),
    ],
)
def test_gedcom_date_parsing(text, expected):
    parsed = gedcom.parse_date(text)
    assert (parsed.qual, parsed.d1, parsed.d2) == expected


@pytest.mark.parametrize("text", ["(desconhecida)", "31 FEB 1920", "13 XXX 1920", "5 1920", "BET 1910 AND 1900"])
def test_gedcom_date_rejects(text):
    with pytest.raises(ValueError):
        gedcom.parse_date(text)


@pytest.mark.parametrize("text", ["1920", "MAY 1920", "13 MAY 1920", "ABT 1920", "BEF 1920", "BET 1900 AND 1910"])
def test_gedcom_date_round_trip(text):
    parsed = gedcom.parse_date(text)
    assert gedcom.format_date(parsed.qual, parsed.d1, parsed.d2) == text


def test_read_gedcom_builds_the_plan():
    plan = gedcom.read_gedcom(SAMPLE.encode("utf-8"))
    assert len(plan.people) == 6 and len(plan.families) == 2 and len(plan.sources) == 1
    jose, ana = plan.people["@I1@"], plan.people["@I2@"]
    assert (jose.given_names, jose.surname, jose.nickname, jose.sex) == ("José Maria", "Conceição", "Zé", "M")
    assert jose.notes == "Primeira linha\nSegunda linha"
    types = {e.type: e for e in jose.events}
    assert types["birth"].date.d1 == "1890-03-12" and types["birth"].source_detail == "fl. 12"
    assert types["death"].date.qual == "about" and types["death"].description == "Pneumonia"
    assert types["occupation"].description == "Lavrador"
    assert jose.life_status == "deceased"
    assert ana.birth_surname == "Reis" and ana.life_status == "deceased"
    assert ana.events[0].date.qual == "between"
    first, second = plan.families
    assert first.union_type == "married" and first.events[0].type == "marriage"
    assert dict(first.children) == {"@I3@": "biological", "@I5@": "foster"}
    assert dict(second.children) == {"@I4@": "adopted"}
    assert any("OBJE" in w for w in plan.warnings)  # fotos referenciadas não são importadas


def test_gedcom_encodings():
    assert gedcom.read_gedcom(SAMPLE.encode("utf-8-sig")).people["@I1@"].surname == "Conceição"
    legacy = SAMPLE.replace("UTF-8", "ANSI").encode("cp1252")
    assert gedcom.read_gedcom(legacy).people["@I1@"].surname == "Conceição"
    assert gedcom.read_gedcom(SAMPLE.encode("utf-16")).people["@I1@"].surname == "Conceição"
    with pytest.raises(gedcom.GedcomError, match="ANSEL"):
        gedcom.read_gedcom(SAMPLE.replace("UTF-8", "ANSEL").encode("utf-8"))


def test_gedcom_without_people_is_rejected():
    with pytest.raises(gedcom.GedcomError):
        gedcom.read_gedcom(b"isto nao e um gedcom\nlinha 2\n")
    with pytest.raises(gedcom.GedcomError):
        gedcom.read_gedcom(b"0 HEAD\n1 CHAR UTF-8\n0 TRLR\n")


def test_unrecognised_date_is_kept_in_the_notes():
    text = SAMPLE.replace("2 DATE 1925", "2 DATE (por volta da guerra)")
    plan = gedcom.read_gedcom(text.encode())
    event = plan.people["@I5@"].events[0]
    assert event.date is None and "por volta da guerra" in event.notes
    assert any("não reconhecida" in w for w in plan.warnings)


# --- Rotas -------------------------------------------------------------------------------------


def test_only_admins_can_use_import_and_export(editor, viewer, client):
    for path in ("/admin/data", "/admin/data/export.ged", "/admin/data/template.xlsx"):
        assert editor.get(path).status_code == 403
        assert viewer.get(path).status_code == 403
        assert client.get(path).status_code == 303
    assert post(editor, "/admin/data/preview").status_code == 403
    assert post(editor, "/admin/data/import", token="a" * 32).status_code == 403


def test_preview_writes_nothing_and_import_does(app):
    admin = admin_of(app)
    preview = upload_preview(admin, "familia.ged", SAMPLE.encode())
    assert preview.status_code == 200 and "6 pessoas" in preview.text and "OBJE" in preview.text
    assert count(app, Person) == 0 and list_backups(app.state.settings) == []

    done = admin.post(
        "/admin/data/import",
        data={"csrf_token": csrf(admin, "/admin/data"), "token": token_of(preview), "skip_duplicates": "1"},
    )
    assert done.status_code == 200 and "Importação concluída" in done.text
    assert (count(app, Person), count(app, Family), count(app, Source)) == (6, 2, 1)
    assert len(list_backups(app.state.settings)) == 1  # cópia de segurança antes de gravar
    with app.state.db.session_factory() as db:
        relations = {c.relation for c in db.scalars(select(FamilyChild))}
        birth = db.scalar(select(Event).where(Event.type == "birth", Event.source_id.is_not(None)))
        assert relations == {"biological", "adopted", "foster"}
        assert birth.source.title == "Registo de batismo" and birth.source_detail == "fl. 12"
        logged = db.scalars(select(ChangeLog.username).where(ChangeLog.action == "create")).all()
        assert logged and set(logged) == {"admin"}  # o histórico regista quem importou
    assert admin.get("/tree").status_code == 200
    assert not list((app.state.settings.data_dir / "imports").glob("*"))  # ficheiro temporário apagado


def test_importing_twice_skips_people_that_already_exist(app):
    admin = admin_of(app)
    do_import(admin, "a.ged", SAMPLE.encode())
    again = upload_preview(admin, "a.ged", SAMPLE.encode())
    assert "6 pessoa(s) já existem" in again.text
    done = do_import(admin, "a.ged", SAMPLE.encode())
    assert "Saltadas (já existiam): 6" in done.text
    assert (count(app, Person), count(app, Family)) == (6, 2)

    do_import(admin, "a.ged", SAMPLE.encode(), skip=False)
    assert count(app, Person) == 12


def test_invalid_uploads_are_rejected_cleanly(app):
    admin = admin_of(app)
    assert upload_preview(admin, "x.pdf", b"%PDF").status_code == 400
    assert upload_preview(admin, "x.ged", b"lixo").status_code == 400
    assert "Não parece ser um GEDCOM" in upload_preview(admin, "x.ged", b"lixo").text
    assert upload_preview(admin, "x.xlsx", b"nao e excel").status_code == 400
    assert admin.post("/admin/data/preview", data={"csrf_token": csrf(admin, "/admin/data")}).status_code == 400
    assert not list((app.state.settings.data_dir / "imports").glob("*"))


def test_upload_size_limit(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, secret_key="x", cookie_secure=False, admin_username="admin",
                              admin_password=ADMIN_PW, max_upload_mb=1))
    admin = admin_of(app)
    big = SAMPLE.encode() + b"0 NOTE " + b"x" * (1100 * 1024) + b"\n"
    assert upload_preview(admin, "grande.ged", big).status_code == 400


def test_import_token_is_validated(app):
    admin = admin_of(app)
    for token in ("../../etc/passwd", "x" * 32, "A" * 32, "", "a" * 32):
        response = admin.post("/admin/data/import", data={"csrf_token": csrf(admin, "/admin/data"), "token": token})
        assert response.status_code == 400 and "expirou" in response.text
    (app.state.settings.data_dir / "imports").mkdir(exist_ok=True)
    assert count(app, Person) == 0


def test_cancel_removes_the_temporary_file(app):
    admin = admin_of(app)
    token = token_of(upload_preview(admin, "a.ged", SAMPLE.encode()))
    assert list((app.state.settings.data_dir / "imports").glob(f"{token}.*"))
    admin.post("/admin/data/cancel", data={"csrf_token": csrf(admin, "/admin/data"), "token": token})
    assert not list((app.state.settings.data_dir / "imports").glob("*"))
    assert count(app, Person) == 0


def test_failed_import_changes_nothing(app, monkeypatch):
    admin = admin_of(app)

    def boom(*args, **kwargs):
        raise RuntimeError("falha a meio")

    preview = upload_preview(admin, "a.ged", SAMPLE.encode())
    monkeypatch.setattr("app.routes.data.apply_plan", boom)
    response = admin.post(
        "/admin/data/import", data={"csrf_token": csrf(admin, "/admin/data"), "token": token_of(preview)}
    )
    assert response.status_code == 500 and "nada foi alterado" in response.text
    assert count(app, Person) == 0


# --- Exportação e ida e volta ------------------------------------------------------------------------


def build_rich_dataset(admin):
    source_url = post(admin, "/sources/new", title="Registo paroquial", author="Arquivo", details="Livro 3",
                      url="https://exemplo.pt/x", notes="Nota da fonte").headers["location"]
    source_id = source_url.rsplit("/", 1)[1]
    long_note = "Linha um\nLinha dois " + "palavra " * 90
    jose = new_person(admin, "José Maria", "Conceição", sex="M", nickname="Zé", notes=long_note,
                      life_status="deceased", birth_date="13/05/1890", birth_place="Lisboa, Portugal",
                      death_date="c. 1965", death_place="Porto", death_cause="Pneumonia", burial_place="Agramonte",
                      occupation="Lavrador")
    ana = new_person(admin, "Ana", "Ferreira", sex="F", birth_surname="Reis", life_status="deceased",
                     birth_date="entre 1893 e 1896")
    antonio = new_person(admin, "António", "Conceição", sex="M", life_status="living", birth_date="1920")
    joana = new_person(admin, "Joana", "Conceição", sex="F", life_status="unknown")
    rui = new_person(admin, "Rui", "Silva", sex="M")
    post(admin, f"/people/{jose}/events", type="baptism", date="1890", place="Lisboa", source_id=source_id,
         source_detail="fl. 12", notes="Batizado em casa")
    post(admin, f"/people/{jose}/events", type="military", date="1910", description="Infantaria 5")
    post(admin, f"/people/{jose}/events", type="other", description="Censo de 1940", date="1940")
    post(admin, f"/people/{jose}/events", type="residence", description="Rua das Flores", place="Lisboa")
    post(admin, f"/people/{ana}/events", type="religion", description="Católica")
    family = new_family(admin, partner1=str(jose), partner2=str(ana), union_type="married", child=str(antonio))
    post(admin, f"/families/{family}/children", person_id=str(joana), relation="foster")
    post(admin, f"/families/{family}/events", type="marriage", date="03/06/1918", place="Lisboa")
    post(admin, f"/families/{family}/events", type="separation", date="1930")
    second = new_family(admin, partner1=str(antonio), union_type="partners", child=str(rui), relation="adopted")
    post(admin, f"/families/{second}/events", type="other", description="Cerimónia civil", date="1950")
    return jose


def test_export_has_the_gedcom_structure(app):
    admin = admin_of(app)
    build_rich_dataset(admin)
    response = admin.get("/admin/data/export.ged")
    assert response.status_code == 200
    assert response.content.startswith(b"\xef\xbb\xbf0 HEAD")
    assert re.fullmatch(r'attachment; filename="arvore-\d{8}\.ged"', response.headers["content-disposition"])
    text = response.content.decode("utf-8-sig")
    for expected in ("1 GEDC", "2 VERS 5.5.1", "1 CHAR UTF-8", "0 @I1@ INDI", "1 NAME José Maria /Conceição/",
                     "2 DATE 13 MAY 1890", "2 DATE ABT 1965", "2 DATE BET 1893 AND 1896", "2 CAUS Pneumonia",
                     "1 OCCU Lavrador", "1 FAMC @F1@", "1 FAMS @F1@", "2 PEDI foster", "1 HUSB @I1@",
                     "1 WIFE @I2@", "2 DATE 3 JUN 1918", "0 @S1@ SOUR", "1 TITL Registo paroquial",
                     "3 PAGE fl. 12", "1 _LIVING Y", "1 _UNION partners", "0 TRLR"):
        assert expected in text, expected
    assert all(len(line) <= 255 for line in text.splitlines())  # limite do GEDCOM 5.5.1


def test_export_then_import_reproduces_the_data(app, tmp_path):
    admin = admin_of(app)
    build_rich_dataset(admin)
    original = snapshot(app)
    exported = admin.get("/admin/data/export.ged").content

    fresh = create_app(Settings(data_dir=tmp_path / "novo", secret_key="y", cookie_secure=False,
                                admin_username="admin", admin_password=ADMIN_PW))
    done = do_import(admin_of(fresh), "arvore.ged", exported)
    assert "Importação concluída" in done.text
    assert snapshot(fresh) == original

    # e a exportação da cópia é idêntica à original
    assert admin_of(fresh).get("/admin/data/export.ged").content == exported


def test_export_of_an_empty_database_is_valid(app):
    text = admin_of(app).get("/admin/data/export.ged").content.decode("utf-8-sig")
    assert text.startswith("0 HEAD") and text.rstrip().endswith("0 TRLR")
    assert "INDI" not in text


# --- Excel e CSV ---------------------------------------------------------------------------------


def make_xlsx(rows, name="Pessoas"):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = name
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_template_is_a_valid_workbook_and_can_be_imported(app):
    admin = admin_of(app)
    response = admin.get("/admin/data/template.xlsx")
    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.content))
    assert workbook.sheetnames == ["Pessoas", "Instruções"]
    assert workbook["Pessoas"]["B1"].value == "Nomes próprios"

    done = do_import(admin, "modelo.xlsx", response.content)
    assert "Importação concluída" in done.text
    assert (count(app, Person), count(app, Family)) == (3, 1)
    with app.state.db.session_factory() as db:
        family = db.scalars(select(Family).options(selectinload(Family.events), selectinload(Family.children))).one()
        assert family.union_type == "married" and len(family.children) == 1
        assert family.events[0].type == "marriage" and family.events[0].date1 == "1918-06-03"
        antonio = db.scalar(select(Person).where(Person.given_names == "António"))
        assert antonio.nickname == "Toni" and antonio.life_status == "living"


def test_excel_with_free_form_columns(app):
    rows = [
        ["Nome completo", "Data de nascimento", "Naturalidade", "Falecimento", "Pai", "Mãe", "Cônjuge", "Obs.", "Cor favorita"],
        ["João da Silva", datetime(1950, 6, 15), "Faro", None, "Manuel Silva", "Rosa Costa", "Maria Santos", "Notas A", "azul"],
        ["Maria Santos", 1952, "Tavira", None, None, None, "João da Silva", None, None],
        ["Manuel Silva", "c. 1920", None, "1999", None, None, "Rosa Costa", None, None],
        ["Rosa Costa", None, None, 2005.0, None, None, None, None, None],
        [None, None, None, None, None, None, None, None, None],
    ]
    admin = admin_of(app)
    preview = upload_preview(admin, "familia.xlsx", make_xlsx(rows))
    assert "Cor favorita" in preview.text  # coluna desconhecida avisada
    assert "nome(s) completo(s)" in preview.text
    do_import(admin, "familia.xlsx", make_xlsx(rows))

    with app.state.db.session_factory() as db:
        joao = db.scalar(select(Person).where(Person.given_names == "João da"))
        assert joao is None  # «da» fica no apelido
        joao = db.scalar(select(Person).where(Person.surname == "da Silva"))
        assert joao.given_names == "João" and joao.notes == "Notas A"
        births = {e.date1 for e in joao.events if e.type == "birth"}
        assert births == {"1950-06-15"}
        manuel = db.scalar(select(Person).where(Person.given_names == "Manuel"))
        assert manuel.life_status == "deceased"
        assert {e.type: e.date1 for e in manuel.events} == {"birth": "1920", "death": "1999"}
        rosa = db.scalar(select(Person).where(Person.given_names == "Rosa"))
        assert {e.date1 for e in rosa.events} == {"2005"}  # 2005.0 vindo do Excel
        assert count(app, Person) == 4  # sem pessoas duplicadas nem inventadas
        pairs = {
            tuple(sorted(x.display_name for x in (f.partner1, f.partner2) if x))
            for f in db.scalars(select(Family))
        }
        assert ("João da Silva", "Maria Santos") in pairs and ("Manuel Silva", "Rosa Costa") in pairs
        parents = db.scalar(
            select(Family).where(Family.partner1_id.in_([manuel.id, rosa.id]), Family.partner2_id.in_([manuel.id, rosa.id]))
        )
        assert [c.person_id for c in parents.children] == [joao.id]


def test_excel_creates_a_person_for_unknown_parent_names(app):
    rows = [["Nome", "Apelido", "Pai"], ["Rui", "Silva", "Carlos Silva"]]
    admin = admin_of(app)
    assert "criei uma pessoa nova" in upload_preview(admin, "a.xlsx", make_xlsx(rows)).text
    do_import(admin, "a.xlsx", make_xlsx(rows))
    with app.state.db.session_factory() as db:
        carlos = db.scalar(select(Person).where(Person.given_names == "Carlos"))
        assert carlos is not None and carlos.sex == "M"
    assert count(app, Family) == 1


def test_csv_with_semicolons_and_legacy_encoding(app):
    csv_text = "Nome completo;Sexo;Data de nascimento;Local de nascimento\nJosé Conceição;M;13/05/1920;São João\n"
    admin = admin_of(app)
    do_import(admin, "pessoas.csv", csv_text.encode("cp1252"))
    with app.state.db.session_factory() as db:
        person = db.scalar(select(Person))
        assert (person.given_names, person.surname, person.sex) == ("José", "Conceição", "M")
        assert db.scalar(select(Place.name)) == "São João"


def test_sheet_without_a_name_column_is_rejected(app):
    admin = admin_of(app)
    response = upload_preview(admin, "x.csv", b"Cor;Animal\nazul;gato\n")
    assert response.status_code == 400 and "coluna de nome" in response.text


def test_sheet_dates_that_cannot_be_read_are_kept(app):
    rows = [["Nome", "Apelido", "Data de nascimento"], ["Ana", "Silva", "no tempo da guerra"]]
    admin = admin_of(app)
    assert "não reconhecida" in upload_preview(admin, "x.xlsx", make_xlsx(rows)).text
    do_import(admin, "x.xlsx", make_xlsx(rows))
    with app.state.db.session_factory() as db:
        assert "no tempo da guerra" in db.scalar(select(Event.notes))
