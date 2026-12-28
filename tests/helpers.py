"""Спільні підробки для тестів: джерело без файлів і приймач, що запам'ятовує пакети."""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from fuelradar.domain.models import PricePoint

RAW_ROW: dict[str, Any] = {
    "station_code": "S1",
    "brand": "OKKO",
    "address": "вул. Тестова, 1",
    "region": "Одеська",
    "fuel": "А-95",
    "price": "54,99",
    "unit": "грн",
    "ts": "2026-11-20T10:00:00",
}


def raw_row(**changes: Any) -> dict[str, Any]:
    """Коректний сирий запис, у якому змінено вказані поля."""
    return {**RAW_ROW, **changes}


class FakeSource:
    """Джерело на п'ять рядків коду: віддає наперед задані записи."""

    def __init__(self, rows: Sequence[dict[str, Any]], name: str = "fake") -> None:
        self.name = name
        self._rows = rows
        self.consumed = 0

    def read(self) -> Iterator[dict[str, Any]]:
        for row in self._rows:
            self.consumed += 1
            yield row


class RecordingSink:
    """Запам'ятовує пакети й відхилені записи; усі записи вважає новими."""

    def __init__(self) -> None:
        self.batches: list[tuple[PricePoint, ...]] = []
        self.rejected: list[tuple[str, str]] = []
        self.flushed = 0

    def save_batch(self, points: Sequence[PricePoint]) -> int:
        self.batches.append(tuple(points))
        return len(points)

    def reject(self, source: str, raw: Mapping[str, Any], reason: str) -> None:
        self.rejected.append((source, reason))

    def flush(self) -> None:
        self.flushed += 1
