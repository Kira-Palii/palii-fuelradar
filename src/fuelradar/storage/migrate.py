"""Запуск міграцій Alembic із коду та підготовка бази до роботи."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.util.exc import CommandError
from sqlalchemy.exc import SQLAlchemyError

from ..errors import StorageError
from .db import make_engine, make_session_factory, session_scope, sqlite_url
from .seed import seed_fuel_types

# Каталог міграцій лежить у корені проєкту (alembic init migrations).
MIGRATIONS_DIR = Path(__file__).resolve().parents[3] / "migrations"


def alembic_config(db_path: Path) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", sqlite_url(db_path).replace("%", "%%"))
    return config


def upgrade(db_path: Path, revision: str = "head") -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        command.upgrade(alembic_config(db_path), revision)
    except (CommandError, SQLAlchemyError, OSError) as exc:
        raise StorageError(f"migration failed: {db_path}") from exc


def current_revision(db_path: Path) -> str | None:
    engine = make_engine(db_path)
    try:
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    except SQLAlchemyError as exc:
        raise StorageError(f"cannot read schema revision: {db_path}") from exc
    finally:
        engine.dispose()


def prepare_database(db_path: Path) -> None:
    """Накочує міграції й додає довідник пального. Безпечно викликати повторно."""
    upgrade(db_path)
    engine = make_engine(db_path)
    try:
        with session_scope(make_session_factory(engine)) as session:
            seed_fuel_types(session)
    finally:
        engine.dispose()
