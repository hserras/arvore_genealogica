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


def test_migrations_match_models(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, secret_key="x", cookie_secure=False))
    with app.state.db.engine.connect() as connection:
        assert "alembic_version" in inspect(connection).get_table_names()
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert diff == []


def test_translations_have_same_keys():
    assert set(TRANSLATIONS["pt"]) == set(TRANSLATIONS["en"])
