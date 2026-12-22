from datetime import datetime, timedelta, timezone

import pytest

from fuelradar.domain.parsing import normalize_fuel, parse_price_kop, to_naive_utc


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("A-95", "A95"),
        ("А-95", "A95"),  # тут перша літера кирилична
        (" a95 ", "A95"),
        ("95", "A95"),
        ("А-92", "A92"),
        ("ДП", "DP"),
        ("diesel", "DP"),
        ("Газ", "LPG"),
        ("LPG", "LPG"),
    ],
)
def test_normalize_fuel_known(raw: str, expected: str) -> None:
    assert normalize_fuel(raw) == expected


@pytest.mark.parametrize("raw", ["", "B-100", "A-95+"])
def test_normalize_fuel_unknown_is_none(raw: str) -> None:
    assert normalize_fuel(raw) is None


@pytest.mark.parametrize(
    "raw, unit, expected",
    [
        ("54,99", "грн", 5499),
        ("54.99", "грн", 5499),
        (54.99, "грн", 5499),
        (55, "грн", 5500),
        (" 54,99 ", "грн/л", 5499),
        ("5499", "коп", 5499),
        (5499, "коп/л", 5499),
        ("54,995", "грн", 5500),  # округлення половини вгору
        ("10", "грн", 1000),  # нижня межа
        ("200", "грн", 20000),  # верхня межа
    ],
)
def test_parse_price_kop_normalizes_units(raw: object, unit: str, expected: int) -> None:
    assert parse_price_kop(raw, unit) == expected


@pytest.mark.parametrize(
    "raw", [None, True, "", "  ", "abc", "NaN", "Infinity", "-5", "0", "5", "999", "200,01"]
)
def test_parse_price_kop_rejects_bad_values(raw: object) -> None:
    with pytest.raises(ValueError):
        parse_price_kop(raw, "грн")


def test_mislabeled_unit_is_caught_by_range() -> None:
    with pytest.raises(ValueError, match="out of range"):
        parse_price_kop("5499", "грн")  # копійки підписані як гривні


def test_unknown_unit_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown price unit"):
        parse_price_kop("54,99", "usd")


def test_naive_time_stays_naive() -> None:
    moment = datetime(2026, 11, 20, 10, 0)
    assert to_naive_utc(moment) == moment


def test_aware_time_is_converted_to_utc() -> None:
    kyiv_winter = timezone(timedelta(hours=2))
    assert to_naive_utc(datetime(2026, 11, 20, 10, 0, tzinfo=kyiv_winter)) == datetime(
        2026, 11, 20, 8, 0
    )
