from dataclasses import FrozenInstanceError
from datetime import datetime, timezone

import pytest

from fuelradar.domain.models import PricePoint

NOW = datetime(2026, 11, 20, 10, 0)


def make(
    station_code: str = "S1",
    region: str = "Одеська",
    fuel_code: str = "A95",
    price_kop: int = 5499,
    collected_at: datetime = NOW,
) -> PricePoint:
    return PricePoint(
        station_code=station_code,
        brand="OKKO",
        address="вул. Тестова, 1",
        region=region,
        fuel_code=fuel_code,
        price_kop=price_kop,
        collected_at=collected_at,
    )


@pytest.mark.parametrize(
    "station_code, region, fuel_code, price_kop",
    [
        (" ", "Одеська", "A95", 5499),
        ("S1", "", "A95", 5499),
        ("S1", "Одеська", " ", 5499),
        ("S1", "Одеська", "A95", 0),
        ("S1", "Одеська", "A95", -1),
    ],
)
def test_invalid_point_is_rejected(
    station_code: str, region: str, fuel_code: str, price_kop: int
) -> None:
    with pytest.raises(ValueError):
        make(station_code, region, fuel_code, price_kop)


def test_aware_datetime_is_rejected() -> None:
    with pytest.raises(ValueError, match="naive UTC"):
        make(collected_at=datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc))


def test_point_is_frozen() -> None:
    point = make()
    with pytest.raises(FrozenInstanceError):
        setattr(point, "price_kop", 1)


def test_equal_points_collapse_in_a_set() -> None:
    assert len({make(), make()}) == 1


def test_key_and_price_in_uah() -> None:
    point = make()
    assert point.key == ("S1", "A95", NOW)
    assert point.price_uah == 54.99
