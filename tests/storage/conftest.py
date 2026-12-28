from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from fuelradar.storage.db import make_engine, make_session_factory
from fuelradar.storage.models import Base
from fuelradar.storage.seed import seed_fuel_types


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    """Порожня база на один тест: у тимчасовому каталозі, не в проєкті."""
    engine = make_engine(tmp_path / "test.db")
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
