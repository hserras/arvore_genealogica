from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

from app.config import Settings
from app.i18n import TRANSLATIONS
from app.main import create_app
from app.models import Base


def test_migrations_match_models(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, secret_key="x", cookie_secure=False))
    with app.state.db.engine.connect() as connection:
        assert "alembic_version" in inspect(connection).get_table_names()
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert diff == []


def test_translations_have_same_keys():
    assert set(TRANSLATIONS["pt"]) == set(TRANSLATIONS["en"])
