from alembic import context
from sqlalchemy import create_engine

from app.config import Settings
from app.models import Base

config = context.config
target_metadata = Base.metadata


def run_migrations() -> None:
    connection = config.attributes.get("connection")
    if connection is None:
        # Uso por linha de comandos: `alembic revision --autogenerate -m "..."`
        db_path = Settings.from_env().data_dir / "arvore.db"
        connection = create_engine(f"sqlite:///{db_path.as_posix()}").connect()
    context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


run_migrations()
