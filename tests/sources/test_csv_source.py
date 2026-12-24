from pathlib import Path

import pytest

from fuelradar.errors import SourceError
from fuelradar.services.pipeline import Pipeline
from fuelradar.sources.csv_file import CsvSource
from tests.helpers import RecordingSink

HEADER = "station_code;brand;address;region;fuel;price;unit;ts\n"
GOOD = "S1;OKKO;вул. Тестова 1;Одеська;А-95;54,99;грн;2026-11-20T10:00:00\n"
IN_KOP = "S2;WOG;вул. Зелена 2;Київська;ДП;5600;коп;2026-11-20T10:05:00\n"
BAD = ";WOG;вул. Зелена 2;Київська;ДП;56,00;грн;2026-11-20T10:05:00\n"


def write(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.write_text(text, encoding=encoding, newline="")
    return path


def test_rows_are_read_as_dicts(tmp_path: Path) -> None:
    path = write(tmp_path / "prices.csv", HEADER + GOOD)

    rows = list(CsvSource(path).read())

    assert rows == [
        {
            "station_code": "S1",
            "brand": "OKKO",
            "address": "вул. Тестова 1",
            "region": "Одеська",
            "fuel": "А-95",
            "price": "54,99",
            "unit": "грн",
            "ts": "2026-11-20T10:00:00",
        }
    ]


def test_excel_bom_is_ignored(tmp_path: Path) -> None:
    path = write(tmp_path / "prices.csv", HEADER + GOOD, encoding="utf-8-sig")

    assert "station_code" in next(iter(CsvSource(path).read()))


def test_custom_delimiter(tmp_path: Path) -> None:
    path = write(tmp_path / "prices.csv", (HEADER + GOOD).replace(";", ","))

    assert next(iter(CsvSource(path, delimiter=",").read()))["region"] == "Одеська"


def test_missing_file_is_a_source_error_with_cause(tmp_path: Path) -> None:
    with pytest.raises(SourceError, match="cannot open") as info:
        list(CsvSource(tmp_path / "no-such.csv").read())

    assert isinstance(info.value.__cause__, FileNotFoundError)


def test_wrong_encoding_is_a_source_error(tmp_path: Path) -> None:
    path = write(tmp_path / "prices.csv", HEADER + GOOD, encoding="cp1251")

    with pytest.raises(SourceError, match="cannot read"):
        list(CsvSource(path).read())


def test_csv_goes_through_the_pipeline(tmp_path: Path) -> None:
    path = write(tmp_path / "prices.csv", HEADER + GOOD + IN_KOP + BAD)
    sink = RecordingSink()

    stats = Pipeline([CsvSource(path)], sink).run()

    assert (stats.read, stats.valid, stats.rejected) == (3, 2, 1)
    assert [point.price_kop for batch in sink.batches for point in batch] == [5499, 5600]
    assert stats.by_source == {"csv": 2}
