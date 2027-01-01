from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from fuelradar.storage.db import make_engine, make_session_factory
from fuelradar.storage.models import Base
from fuelradar.storage.seed import seed_fuel_types

ENV_NAMES = ("API_BASE_URL", "API_TOKEN", "ADMIN_TOKEN", "DB_PATH", "LOG_LEVEL", "BATCH_SIZE")


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Порожнє середовище без .env: налаштування беруться зі значень за замовчуванням."""
    monkeypatch.chdir(tmp_path)
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    """Порожня база на один тест: у тимчасовому каталозі, не в проєкті."""
    engine = make_engine(tmp_path / "test.db", shared_threads=True)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def factory(engine: Engine) -> sessionmaker[Session]:
    factory = make_session_factory(engine)
    with factory.begin() as session:
        seed_fuel_types(session)
    return factory


@pytest.fixture
def session(factory: sessionmaker[Session]) -> Iterator[Session]:
    db = factory()
    yield db
    db.close()
