from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from app.config import Settings
from app.db import MIGRATIONS_DIR, Database
from app.i18n import TRANSLATIONS
from app.main import create_app
from app.models import Base


def test_migration_backfills_search_text(tmp_path):
    db = Database(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with db.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0001")
        connection.execute(
            text(
                "INSERT INTO people (given_names, surname, birth_surname, nickname, sex, notes,"
                " created_at, updated_at) VALUES ('João', 'Conceição', '', 'Zé', 'M', '',"
                " datetime('now'), datetime('now'))"
            )
        )
        command.upgrade(config, "head")
        stored = connection.execute(text("SELECT search_text FROM people")).scalar()
    assert " ".join(stored.split()) == "joao conceicao ze"


def test_migration_keeps_existing_events(tmp_path):
    db = Database(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with db.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0002")
        connection.execute(
            text(
                "INSERT INTO people (given_names, surname, birth_surname, nickname, sex, notes,"
                " search_text, created_at, updated_at) VALUES ('Ana', 'Silva', '', '', 'F', '',"
                " 'ana silva', datetime('now'), datetime('now'))"
            )
        )
        connection.execute(
            text(
                "INSERT INTO events (person_id, type, description, notes, created_at, updated_at)"
                " VALUES (1, 'birth', '', '', datetime('now'), datetime('now'))"
            )
        )
        command.upgrade(config, "head")
        row = connection.execute(text("SELECT type, source_id, source_detail FROM events")).one()
    assert tuple(row) == ("birth", None, "")


def test_migration_marks_people_with_a_death_event_as_deceased(tmp_path):
    db = Database(tmp_path / "old.db")
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    with db.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0003")
        for name in ("Falecido", "Outro"):
            connection.execute(
                text(
                    "INSERT INTO people (given_names, surname, birth_surname, nickname, sex, notes,"
                    " search_text, created_at, updated_at) VALUES (:n, 'Silva', '', '', 'U', '',"
                    " 'x', datetime('now'), datetime('now'))"
                ),
                {"n": name},
            )
        connection.execute(
            text(
                "INSERT INTO events (person_id, type, description, notes, source_detail, created_at,"
                " updated_at) VALUES (1, 'death', '', '', '', datetime('now'), datetime('now'))"
            )
        )
        command.upgrade(config, "head")
        rows = connection.execute(text("SELECT given_names, life_status FROM people ORDER BY id")).all()
    assert [tuple(r) for r in rows] == [("Falecido", "deceased"), ("Outro", "unknown")]


def test_migrations_match_models(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, secret_key="x", cookie_secure=False))
    with app.state.db.engine.connect() as connection:
        assert "alembic_version" in inspect(connection).get_table_names()
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert diff == []


def test_translations_have_same_keys():
    assert set(TRANSLATIONS["pt"]) == set(TRANSLATIONS["en"])
