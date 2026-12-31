from collections.abc import Iterator, Sequence
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from fuelradar.api.app import create_app
from fuelradar.api.deps import get_session
from fuelradar.domain.models import PricePoint
from fuelradar.security import hash_token
from fuelradar.services.observations import ObservationService
from fuelradar.services.pipeline import Pipeline
from fuelradar.storage.accounts import SqlAccounts
from fuelradar.storage.observation_store import SqlObservationStore
from fuelradar.storage.sink import SqlPriceSink
from tests.helpers import FakeSource, raw_row

T0 = datetime(2026, 11, 10, 6, 0)
USER_TOKEN = "user-token-1"
OTHER_TOKEN = "other-token-2"
ADMIN_TOKEN = "admin-token-3"


def row(station: str, fuel: str, price: str, day: int, region: str = "Одеська") -> dict[str, Any]:
    """Сирий запис ціни: day — номер доби від 10 листопада 2026."""
    return raw_row(
        station_code=station,
        brand="OKKO",
        address=f"вул. {station}, 1",
        region=region,
        fuel=fuel,
        price=price,
        unit="грн",
        ts=(T0 + timedelta(days=day)).isoformat(),
    )


def ingest(factory: sessionmaker[Session], rows: list[dict[str, Any]]) -> None:
    """Те саме складання, що й у команді collect: ціни, спостереження й сповіщення — разом."""

    def observe(session: Session, inserted: Sequence[PricePoint]) -> None:
        batch = ObservationService(SqlObservationStore(session)).process(inserted)
        SqlAccounts(session).notify_opened(batch.opened)

    sink = SqlPriceSink(factory, observer=observe)
    Pipeline([FakeSource(rows)], sink).run()


SEED_ROWS = [
    # S1, А-95: стрибок (доба 1–2), повернення в норму (доба 3–4), новий стрибок (доба 5)
    *[
        row("S1", "A95", price, day)
        for day, price in enumerate(["55,00", "59,00", "61,00", "55,00", "54,00", "59,50"])
    ],
    row("S1", "DP", "56,00", 0),
    row("S1", "DP", "57,00", 1),
    row("S2", "A95", "56,00", 0, region="Київська"),
    row("S2", "A95", "56,50", 1, region="Київська"),
    row("S3", "LPG", "31,00", 0, region="Київська"),
    row("S3", "LPG", "31,50", 1, region="Київська"),
]


@pytest.fixture
def seeded(factory: sessionmaker[Session]) -> None:
    """Дані з відомими числами: 3 АЗС, 12 цін, 2 спостереження (закрите й відкрите)."""
    ingest(factory, SEED_ROWS)


@pytest.fixture
def tokens(session: Session) -> dict[str, str]:
    accounts = SqlAccounts(session)
    accounts.create_user("kira", hash_token(USER_TOKEN), "user")
    accounts.create_user("olena", hash_token(OTHER_TOKEN), "user")
    accounts.create_user("admin", hash_token(ADMIN_TOKEN), "admin")
    return {"user": USER_TOKEN, "other": OTHER_TOKEN, "admin": ADMIN_TOKEN}


@pytest.fixture
def app(session: Session) -> Iterator[FastAPI]:
    """Застосунок, у якому справжню сесію підмінено тестовою."""
    application = create_app()
    application.dependency_overrides[get_session] = lambda: session
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
