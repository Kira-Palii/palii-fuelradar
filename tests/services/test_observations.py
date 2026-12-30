from datetime import datetime, timedelta

from fuelradar.domain.models import PricePoint
from fuelradar.domain.observation import Observation
from fuelradar.services.observations import ObservationService
from tests.helpers import InMemoryObservationStore

T0 = datetime(2026, 11, 10, 6, 0)
THRESHOLDS = {"A95": 5800, "DP": 5950}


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


def service() -> tuple[ObservationService, InMemoryObservationStore]:
    store = InMemoryObservationStore(THRESHOLDS)
    return ObservationService(store), store


def test_series_of_exceedances_gives_one_observation_with_the_maximum() -> None:
    """Критерій 1: серія перевищень створює одне спостереження з оновленим максимумом."""
    observations, store = service()

    report = observations.process([point(5900, 0), point(6300, 1), point(6000, 2)])

    assert len(report.opened) == 1
    assert report.closed == []
    assert len(store.rows) == 1
    assert store.rows[0].max_price_kop == 6300
    assert store.rows[0].is_open


def test_two_normal_prices_close_the_observation_and_set_duration() -> None:
    """Критерій 2: повернення в норму закриває спостереження й фіксує тривалість."""
    observations, store = service()

    report = observations.process([point(5900, 0), point(6100, 1), point(5500, 2), point(5400, 3)])

    assert len(report.closed) == 1
    assert len(store.rows) == 1
    closed = store.rows[0]
    assert not closed.is_open
    assert closed.duration_s == 3 * 24 * 3600
    assert closed.max_price_kop == 6100


def test_one_normal_price_is_not_enough() -> None:
    observations, store = service()

    observations.process([point(5900, 0), point(5500, 1)])

    assert store.rows[0].is_open
    assert store.rows[0].normal_streak == 1


def test_state_is_kept_between_batches() -> None:
    observations, store = service()

    first = observations.process([point(5900, 0), point(5500, 1)])
    second = observations.process([point(5400, 2)])

    assert (len(first.opened), len(first.closed)) == (1, 0)
    assert (len(second.opened), len(second.closed)) == (0, 1)
    assert len(store.rows) == 1
    assert not store.rows[0].is_open


def test_points_inside_a_batch_are_processed_in_time_order() -> None:
    observations, store = service()

    observations.process([point(5400, 3), point(5900, 0), point(5500, 2), point(6100, 1)])

    assert len(store.rows) == 1
    assert store.rows[0].max_price_kop == 6100
    assert not store.rows[0].is_open


def test_one_batch_may_contain_several_lifecycles() -> None:
    observations, store = service()
    prices = [5900, 5500, 5400, 5900, 6200, 5500, 5400, 5900]

    report = observations.process([point(price, day) for day, price in enumerate(prices)])

    assert (len(report.opened), len(report.closed)) == (3, 2)
    assert len(store.rows) == 3
    assert [row.is_open for row in store.rows] == [False, False, True]


def test_pairs_are_independent() -> None:
    observations, store = service()

    observations.process(
        [
            point(5900, 0, station="S1"),
            point(5500, 0, station="S2"),
            point(5900, 0, station="S1", fuel="DP"),  # 59,00 для ДП ще в нормі (поріг 59,50)
        ]
    )

    assert [row.pair for row in store.rows] == [("S1", "A95")]


def test_normal_prices_create_nothing() -> None:
    observations, store = service()

    report = observations.process([point(5500, day) for day in range(5)])

    assert (report.opened, report.closed, store.rows) == ([], [], [])


def test_empty_batch_does_nothing() -> None:
    observations, store = service()

    assert observations.process([]).opened == []
    assert store.rows == []


def test_rebuild_gives_the_same_result_as_batches() -> None:
    prices = [5900, 6100, 5500, 5400, 5700, 5900, 5500, 5900, 5400, 5300]
    points = [point(price, day) for day, price in enumerate(prices)]

    incremental, incremental_store = service()
    for chunk in (points[:3], points[3:4], points[4:]):
        incremental.process(chunk)

    rebuilt, rebuilt_store = service()
    rebuilt_store.history_points = points
    report = rebuilt.rebuild()

    assert rebuilt_store.rows == incremental_store.rows
    assert len(report.opened) == len(incremental_store.rows)


def test_rebuild_discards_old_observations() -> None:
    observations, store = service()
    store.rows = [Observation("OLD", "A95", T0, 7000)]
    store.history_points = [point(5500, 0)]

    report = observations.rebuild()

    assert store.rows == []
    assert report.opened == []
