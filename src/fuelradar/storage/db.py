"""Підключення до бази, фабрика сесій і межа транзакції."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from ..errors import StorageError


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


def make_engine(path: Path, echo: bool = False, shared_threads: bool = False) -> Engine:
    """shared_threads=True потрібен вебсерверу: запити обробляються в різних потоках."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connect_args = {"check_same_thread": False} if shared_threads else {}
    engine = create_engine(sqlite_url(path), echo=echo, connect_args=connect_args)

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(connection: Any, _record: Any) -> None:
        # SQLite за замовчуванням ігнорує зовнішні ключі.
        connection.execute("PRAGMA foreign_keys=ON")

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Одна транзакція: коміт на виході, відкат на будь-якій помилці."""
    session = factory()
    try:
        yield session
        session.commit()
    except StorageError:
        session.rollback()
        raise
    except Exception as exc:
        session.rollback()
        raise StorageError("transaction failed") from exc
    finally:
        session.close()
