from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta

import pytest

from fuelradar.domain.models import PricePoint
from fuelradar.domain.observation import Event, Observation, advance

THRESHOLD = 5800
T0 = datetime(2026, 11, 10, 6, 0)


def point(price: int, day: int = 0) -> PricePoint:
    return PricePoint(
        station_code="S1",
        brand="OKKO",
        address="вул. Тестова, 1",
        region="Одеська",
        fuel_code="A95",
        price_kop=price,
        collected_at=T0 + timedelta(days=day),
    )


def opened(max_price: int = 6000, streak: int = 0) -> Observation:
    return Observation("S1", "A95", T0, max_price, streak)


def test_normal_price_without_observation_does_nothing() -> None:
    assert advance(None, point(5500), THRESHOLD) == (None, Event.NONE)


def test_price_equal_to_threshold_is_still_normal() -> None:
    assert advance(None, point(THRESHOLD), THRESHOLD) == (None, Event.NONE)


def test_first_exceedance_opens_an_observation() -> None:
    result, event = advance(None, point(5900, day=3), THRESHOLD)

    assert event is Event.OPENED
    assert result == Observation("S1", "A95", T0 + timedelta(days=3), 5900)
    assert result is not None
    assert result.is_open
    assert result.duration_s is None


def test_next_exceedance_only_raises_the_maximum() -> None:
    result, event = advance(opened(6000), point(6300), THRESHOLD)

    assert event is Event.UPDATED
    assert result is not None
    assert result.max_price_kop == 6300
    assert result.opened_at == T0


def test_lower_exceedance_does_not_lower_the_maximum() -> None:
    result, _ = advance(opened(6300), point(5900), THRESHOLD)

    assert result is not None
    assert result.max_price_kop == 6300


def test_exceedance_resets_the_normal_streak() -> None:
    result, event = advance(opened(streak=1), point(5900), THRESHOLD)

    assert event is Event.UPDATED
    assert result is not None
    assert result.normal_streak == 0


def test_first_normal_price_does_not_close() -> None:
    result, event = advance(opened(), point(5500), THRESHOLD)

    assert event is Event.COOLING
    assert result is not None
    assert (result.normal_streak, result.is_open) == (1, True)


def test_second_normal_price_in_a_row_closes_with_duration() -> None:
    result, event = advance(opened(streak=1), point(5500, day=4), THRESHOLD)

    assert event is Event.CLOSED
    assert result is not None
    assert not result.is_open
    assert result.closed_at == T0 + timedelta(days=4)
    assert result.duration_s == 4 * 24 * 3600
    assert result.max_price_kop == 6000


def test_normal_prices_must_be_consecutive() -> None:
    step1, _ = advance(opened(), point(5500, day=1), THRESHOLD)
    step2, _ = advance(step1, point(5900, day=2), THRESHOLD)  # знову вище норми
    step3, event = advance(step2, point(5500, day=3), THRESHOLD)

    assert event is Event.COOLING
    assert step3 is not None
    assert step3.is_open
    assert step3.normal_streak == 1


def test_observation_is_immutable() -> None:
    observation = opened()

    with pytest.raises(FrozenInstanceError):
        observation.max_price_kop = 1  # type: ignore[misc]  # frozen: саме це ми й перевіряємо
