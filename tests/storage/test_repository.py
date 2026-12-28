import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from fuelradar.domain.models import PricePoint
from fuelradar.errors import StorageError
from fuelradar.storage.db import session_scope
from fuelradar.storage.models import (
    ObservationRow,
    PriceRow,
    RegionRow,
    RejectedRow,
    StationRow,
)
from fuelradar.storage.repository import SqlPriceRepository, make_rejected

T0 = datetime(2026, 11, 20, 6, 0)


def point(
    station: str = "S1",
    fuel: str = "A95",
    price: int = 5499,
    at: datetime = T0,
    region: str = "Одеська",
) -> PricePoint:
    return PricePoint(
        station_code=station,
        brand="OKKO",
        address="вул. Тестова, 1",
        region=region,
        fuel_code=fuel,
        price_kop=price,
        collected_at=at,
    )


def test_empty_storage(session: Session) -> None:
    repository = SqlPriceRepository(session)

    assert repository.count_prices() == 0
    assert repository.count_rejected() == 0
    assert repository.add_points([]) == []


def test_points_are_written_and_returned(session: Session) -> None:
    repository = SqlPriceRepository(session)
    points = [point("S1"), point("S2", "DP", 5600)]

    inserted = repository.add_points(points)

    assert inserted == points
    assert repository.count_prices() == 2


def test_second_write_of_the_same_data_adds_nothing(session: Session) -> None:
    repository = SqlPriceRepository(session)
    points = [point("S1"), point("S2")]
    repository.add_points(points)

    assert repository.add_points(points) == []
    assert repository.count_prices() == 2


def test_duplicate_inside_one_batch_is_written_once(session: Session) -> None:
    repository = SqlPriceRepository(session)

    inserted = repository.add_points([point(price=5499), point(price=5999)])

    assert [p.price_kop for p in inserted] == [5499]  # перше значення виграє
    assert repository.count_prices() == 1


def test_other_fuel_or_other_time_is_another_row(session: Session) -> None:
    repository = SqlPriceRepository(session)
    batch = [point(), point(fuel="A92"), point(at=T0 + timedelta(days=1))]

    assert len(repository.add_points(batch)) == 3


def test_regions_and_stations_are_created_once(session: Session) -> None:
    repository = SqlPriceRepository(session)
    repository.add_points([point("S1"), point("S1", "DP"), point("S2", region="Київська")])
    repository.add_points([point("S1", at=T0 + timedelta(days=1))])

    assert session.scalar(select(func.count()).select_from(RegionRow)) == 2
    assert session.scalar(select(func.count()).select_from(StationRow)) == 2


def test_time_survives_the_round_trip_as_naive_utc(session: Session) -> None:
    SqlPriceRepository(session).add_points([point()])

    stored = session.scalars(select(PriceRow.collected_at)).one()

    assert stored == T0
    assert stored.tzinfo is None


def test_large_batch_is_split_into_chunks(session: Session) -> None:
    repository = SqlPriceRepository(session)
    batch = [point(f"S{n}", at=T0 + timedelta(minutes=n)) for n in range(450)]

    assert len(repository.add_points(batch)) == 450
    assert repository.count_prices() == 450


def test_unknown_fuel_is_a_storage_error_with_a_hint(session: Session) -> None:
    with pytest.raises(StorageError, match="init-db"):
        SqlPriceRepository(session).add_points([point(fuel="B100")])


def test_rejected_records_keep_raw_data_and_reason(session: Session) -> None:
    repository = SqlPriceRepository(session)
    item = make_rejected("csv", {"station_code": "", "fuel": "А-95"}, "station_code: too short")

    assert repository.add_rejected([item]) == 1

    row = session.scalars(select(RejectedRow)).one()
    assert row.source == "csv"
    assert row.reason == "station_code: too short"
    assert json.loads(row.raw) == {"station_code": "", "fuel": "А-95"}
    assert row.created_at.tzinfo is None


def test_same_rejected_record_is_not_written_twice(session: Session) -> None:
    repository = SqlPriceRepository(session)
    item = make_rejected("api", {"price": "abc"}, "price: not a number")

    assert repository.add_rejected([item]) == 1
    assert repository.add_rejected([item]) == 0
    assert repository.count_rejected() == 1


def test_failed_transaction_rolls_everything_back(factory: sessionmaker[Session]) -> None:
    """Помилка в середині транзакції не має лишити половину записів."""
    with (
        pytest.raises(StorageError, match="transaction failed"),
        session_scope(factory) as session,
    ):
        SqlPriceRepository(session).add_points([point(), point("S2")])
        raise RuntimeError("щось пішло не так уже після запису")

    with session_scope(factory) as session:
        repository = SqlPriceRepository(session)
        assert repository.count_prices() == 0
        assert session.scalar(select(func.count()).select_from(StationRow)) == 0


def test_foreign_keys_are_enforced(session: Session) -> None:
    session.add(PriceRow(station_id=999, fuel_type_id=1, price_kop=5000, collected_at=T0))

    with pytest.raises(IntegrityError):
        session.flush()


def test_price_must_be_positive(session: Session) -> None:
    SqlPriceRepository(session).add_points([point()])
    session.add(PriceRow(station_id=1, fuel_type_id=1, price_kop=0, collected_at=T0 + timedelta(1)))

    with pytest.raises(IntegrityError):
        session.flush()


def test_only_one_open_observation_per_station_and_fuel(session: Session) -> None:
    SqlPriceRepository(session).add_points([point()])

    def observation(status: str) -> ObservationRow:
        return ObservationRow(
            station_id=1,
            fuel_type_id=1,
            status=status,
            opened_at=T0,
            max_price_kop=6000,
        )

    session.add_all([observation("closed"), observation("closed"), observation("open")])
    session.flush()  # закритих може бути скільки завгодно, відкрите — одне

    session.add(observation("open"))
    with pytest.raises(IntegrityError):
        session.flush()
