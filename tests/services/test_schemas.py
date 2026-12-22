from datetime import datetime
from typing import Any

import pytest
from pydantic import ValidationError

from fuelradar.services.schemas import PriceIn, describe_error

RAW: dict[str, Any] = {
    "station_code": "S1",
    "brand": "OKKO",
    "region": "  Одеська  ",
    "address": "вул. Тестова, 1",
    "fuel": "А-95",
    "price": "54,99",
    "unit": "грн",
    "ts": "2026-11-20T10:00:00",
}


def row(**changes: Any) -> dict[str, Any]:
    return {**RAW, **changes}


def test_valid_row_becomes_domain_point() -> None:
    point = PriceIn.model_validate(RAW).to_domain()

    assert point.station_code == "S1"
    assert point.region == "Одеська"  # зайві пробіли прибрано
    assert point.fuel_code == "A95"  # кирилична А приведена до латинської
    assert point.price_kop == 5499
    assert point.collected_at == datetime(2026, 11, 20, 10, 0)


def test_price_in_kopecks_gives_same_result() -> None:
    in_uah = PriceIn.model_validate(RAW).to_domain()
    in_kop = PriceIn.model_validate(row(price="5499", unit="коп")).to_domain()

    assert in_uah.price_kop == in_kop.price_kop


def test_time_with_timezone_is_converted_to_utc() -> None:
    point = PriceIn.model_validate(row(ts="2026-11-20T10:00:00+02:00")).to_domain()

    assert point.collected_at == datetime(2026, 11, 20, 8, 0)


def test_field_can_be_passed_by_its_own_name() -> None:
    data = {key: value for key, value in RAW.items() if key != "ts"}
    data["collected_at"] = "2026-11-20T10:00:00"

    assert PriceIn.model_validate(data).to_domain().collected_at == datetime(2026, 11, 20, 10, 0)


@pytest.mark.parametrize(
    "changes",
    [
        {"station_code": ""},
        {"station_code": "   "},
        {"region": "  "},
        {"fuel": "B-100"},
        {"price": "abc"},
        {"price": None},
        {"price": "999"},
        {"unit": "usd"},
        {"ts": "вчора"},
    ],
)
def test_bad_row_raises_validation_error(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PriceIn.model_validate(row(**changes))


def test_missing_required_field_is_reported() -> None:
    data = {key: value for key, value in RAW.items() if key != "region"}

    with pytest.raises(ValidationError) as info:
        PriceIn.model_validate(data)

    assert "region" in describe_error(info.value)


def test_describe_error_names_the_problem() -> None:
    with pytest.raises(ValidationError) as info:
        PriceIn.model_validate(row(price="abc"))

    assert "price" in describe_error(info.value)
