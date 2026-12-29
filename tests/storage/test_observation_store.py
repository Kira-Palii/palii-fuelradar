from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from fuelradar.domain.models import PricePoint
from fuelradar.domain.observation import Observation
from fuelradar.errors import StorageError
from fuelradar.services.observations import ObservationReport, ObservationService
from fuelradar.services.pipeline import Pipeline
from fuelradar.storage.db import session_scope
from fuelradar.storage.models import ObservationRow, PriceRow
from fuelradar.storage.observation_store import SqlObservationStore
from fuelradar.storage.repository import SqlPriceRepository
from fuelradar.storage.sink import SqlPriceSink
from tests.helpers import FakeSource, raw_row

T0 = datetime(2026, 11, 10, 6, 0)


def point(price: int, day: int, station: str = "S1", fuel: str = "A95") -> PricePoint:
    return PricePoint(
        station_code=station,
        brand="OKKO",
        address="вул. Тестова, 1",
        region="Одеська",
        fuel_code=fuel,
        price_kop=price,
        collected_at=T0 + timedelta(days=day),
    )


def csv_row(price: str, day: int, unit: str = "грн", station: str = "S1") -> dict[str, Any]:
    stamp = (T0 + timedelta(days=day)).isoformat()
    return raw_row(station_code=station, price=price, unit=unit, ts=stamp)


class Collector:
    """Підключає службу спостережень до приймача й збирає її звіти."""

    def __init__(self) -> None:
        self.report = ObservationReport()

    def __call__(self, session: Session, inserted: Any) -> None:
        self.report.merge(ObservationService(SqlObservationStore(session)).process(inserted))


def run(
    factory: sessionmaker[Session], rows: list[dict[str, Any]], batch_size: int = 500
) -> Collector:
    collector = Collector()
    sink = SqlPriceSink(factory, observer=collector)
    Pipeline([FakeSource(rows)], sink, batch_size=batch_size).run()
    return collector


def observations(factory: sessionmaker[Session]) -> list[ObservationRow]:
    with factory() as session:
        return list(session.scalars(select(ObservationRow).order_by(ObservationRow.id)))


def count_prices(factory: sessionmaker[Session]) -> int:
    with factory() as session:
        return int(session.scalar(select(func.count()).select_from(PriceRow)) or 0)


def test_thresholds_come_from_the_reference_table(session: Session) -> None:
    thresholds = SqlObservationStore(session).thresholds()

    assert thresholds == {"A95": 5800, "A92": 5500, "DP": 5950, "LPG": 3300}


def test_save_creates_updates_and_closes_one_row(session: Session) -> None:
    SqlPriceRepository(session).add_points([point(5500, 0)])
    store = SqlObservationStore(session)
    observation = Observation("S1", "A95", T0, 5900)

    store.save(observation)
    store.save(Observation("S1", "A95", T0, 6200, normal_streak=1))
    assert len(store.open_observations([("S1", "A95")])) == 1

    closed_at = T0 + timedelta(days=2)
    store.save(Observation("S1", "A95", T0, 6200, 2, closed_at))

    rows = session.scalars(select(ObservationRow)).all()
    assert len(rows) == 1
    assert (rows[0].status, rows[0].max_price_kop, rows[0].duration_s) == ("closed", 6200, 172800)
    assert store.open_observations([("S1", "A95")]) == {}


def test_new_observation_after_a_closed_one_is_a_new_row(session: Session) -> None:
    SqlPriceRepository(session).add_points([point(5500, 0)])
    store = SqlObservationStore(session)
    store.save(Observation("S1", "A95", T0, 5900, 2, T0 + timedelta(days=2)))

    store.save(Observation("S1", "A95", T0 + timedelta(days=5), 6000))

    statuses = session.scalars(select(ObservationRow.status).order_by(ObservationRow.id)).all()
    assert statuses == ["closed", "open"]


def test_history_is_ordered_and_rebuilt_into_domain_objects(session: Session) -> None:
    SqlPriceRepository(session).add_points(
        [point(5500, 1), point(5600, 0), point(5700, 0, station="S2"), point(3000, 0, fuel="LPG")]
    )

    history = list(SqlObservationStore(session).history())

    assert [(p.station_code, p.fuel_code, p.price_kop) for p in history] == [
        ("S1", "A95", 5600),
        ("S1", "A95", 5500),
        ("S1", "LPG", 3000),
        ("S2", "A95", 5700),
    ]
    assert history[0].region == "Одеська"


def test_series_of_exceedances_in_different_units_is_one_observation(
    factory: sessionmaker[Session],
) -> None:
    """Критерії 1 і 3: ціни в гривнях і в копійках порівнюються однаково."""
    run(factory, [csv_row("59,00", 0), csv_row("6300", 1, "коп"), csv_row("60.50", 2)])

    rows = observations(factory)
    assert len(rows) == 1
    assert (rows[0].status, rows[0].max_price_kop) == ("open", 6300)


def test_return_to_normal_closes_the_observation_with_duration(
    factory: sessionmaker[Session],
) -> None:
    """Критерій 2: повернення в норму закриває спостереження й фіксує тривалість."""
    run(
        factory,
        [csv_row("59,00", 0), csv_row("61,00", 1), csv_row("55,00", 2), csv_row("5400", 3, "коп")],
    )

    rows = observations(factory)
    assert len(rows) == 1
    assert rows[0].status == "closed"
    assert rows[0].duration_s == 3 * 24 * 3600
    assert rows[0].closed_at == T0 + timedelta(days=3)
    assert rows[0].max_price_kop == 6100


def test_observations_are_the_same_whatever_the_batch_size(
    factory: sessionmaker[Session],
) -> None:
    prices = ["59,00", "61,00", "55,00", "54,00", "57,00", "59,50", "55,00", "54,00"]
    rows = [csv_row(price, day) for day, price in enumerate(prices)]

    run(factory, rows, batch_size=3)

    states = [(r.status, r.max_price_kop, r.normal_streak) for r in observations(factory)]
    assert states == [("closed", 6100, 2), ("closed", 5950, 2)]


def test_second_run_does_not_change_observations(factory: sessionmaker[Session]) -> None:
    rows = [csv_row("59,00", 0), csv_row("55,00", 1), csv_row("55,00", 2), csv_row("60,00", 3)]
    run(factory, rows)
    before = [(r.status, r.max_price_kop, r.normal_streak) for r in observations(factory)]

    second = run(factory, rows)

    after = [(r.status, r.max_price_kop, r.normal_streak) for r in observations(factory)]
    assert before == after == [("closed", 5900, 2), ("open", 6000, 0)]
    assert (second.report.opened, second.report.closed) == ([], [])


def test_failure_in_the_observer_rolls_back_the_prices_too(
    factory: sessionmaker[Session],
) -> None:
    """Зміна стану й запис показників виконуються в одній транзакції."""

    def broken(session: Session, inserted: Any) -> None:
        SqlObservationStore(session).save(Observation("S1", "A95", T0, 5900))
        raise RuntimeError("збій після збереження спостереження")

    sink = SqlPriceSink(factory, observer=broken)

    with pytest.raises(StorageError, match="transaction failed"):
        Pipeline([FakeSource([csv_row("59,00", 0)])], sink).run()

    assert count_prices(factory) == 0
    assert observations(factory) == []


def test_rebuild_matches_incremental_processing(factory: sessionmaker[Session]) -> None:
    prices = ["59,00", "61,00", "55,00", "54,00", "57,00", "59,50", "55,00", "60,00"]
    run(factory, [csv_row(price, day) for day, price in enumerate(prices)], batch_size=3)
    incremental = [(r.status, r.max_price_kop, r.opened_at) for r in observations(factory)]

    with session_scope(factory) as session:
        report = ObservationService(SqlObservationStore(session)).rebuild()

    rebuilt = [(r.status, r.max_price_kop, r.opened_at) for r in observations(factory)]
    assert rebuilt == incremental
    assert (len(report.opened), len(report.closed)) == (2, 1)


def test_rebuild_removes_stale_observations(factory: sessionmaker[Session]) -> None:
    run(factory, [csv_row("55,00", 0)])
    with session_scope(factory) as session:
        SqlObservationStore(session).save(Observation("S1", "A95", T0, 9000))

    with session_scope(factory) as session:
        ObservationService(SqlObservationStore(session)).rebuild()

    assert observations(factory) == []
