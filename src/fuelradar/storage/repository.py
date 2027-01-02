"""Репозиторій цін: приймає й віддає доменні об'єкти, SQL лишається всередині."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import batched
from typing import Any, cast

from sqlalchemy import CursorResult, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from ..domain.models import PricePoint
from ..errors import StorageError
from .models import FuelTypeRow, PriceRow, RegionRow, RejectedRow, StationRow

INSERT_CHUNK = 200  # рядків в одному INSERT: 4 параметри × 200 < 999, ліміт старих SQLite
LOOKUP_CHUNK = 500


@dataclass(frozen=True, slots=True)
class RejectedItem:
    source: str
    raw: str
    reason: str

    @property
    def fingerprint(self) -> str:
        """Однаковий запис із того самого джерела дає той самий відбиток."""
        return hashlib.sha256(f"{self.source}\n{self.raw}".encode()).hexdigest()


def make_rejected(source: str, raw: Mapping[str, Any], reason: str) -> RejectedItem:
    text = json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str)
    return RejectedItem(source=source, raw=text, reason=reason)


class SqlPriceRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add_points(self, points: Sequence[PricePoint]) -> list[PricePoint]:
        """Записує пачку. Повертає лише справді нові точки: повтори база ігнорує сама."""
        if not points:
            return []
        region_ids = self._region_ids({point.region for point in points})
        station_ids = self._station_ids(points, region_ids)
        fuel_ids = self._fuel_ids({point.fuel_code for point in points})

        wanted: dict[tuple[int, int, datetime], PricePoint] = {}
        rows: list[dict[str, Any]] = []
        for point in points:
            key = (station_ids[point.station_code], fuel_ids[point.fuel_code], point.collected_at)
            if key in wanted:  # дублікат усередині пачки: перше значення виграє
                continue
            wanted[key] = point
            rows.append(
                {
                    "station_id": key[0],
                    "fuel_type_id": key[1],
                    "price_kop": point.price_kop,
                    "collected_at": point.collected_at,
                }
            )

        # Список передається параметрами, а не в .values(): SQLAlchemy компілює INSERT один раз
        # і бере його з кешу. Профілювання показало, що компіляція забирала понад третину часу.
        statement = (
            sqlite_insert(PriceRow.__table__)  # type: ignore[arg-type]
            .on_conflict_do_nothing(index_elements=["station_id", "fuel_type_id", "collected_at"])
            .returning(PriceRow.station_id, PriceRow.fuel_type_id, PriceRow.collected_at)
        )
        return [
            wanted[(station_id, fuel_id, collected_at)]
            for station_id, fuel_id, collected_at in self._session.execute(statement, rows)
        ]

    def add_rejected(self, items: Sequence[RejectedItem]) -> int:
        """Записує відхилені записи; той самий запис удруге не додається."""
        written = 0
        for chunk in batched(items, INSERT_CHUNK):
            statement = (
                sqlite_insert(RejectedRow)
                .values(
                    [
                        {
                            "source": item.source,
                            "fingerprint": item.fingerprint,
                            "raw": item.raw,
                            "reason": item.reason,
                        }
                        for item in chunk
                    ]
                )
                .on_conflict_do_nothing(index_elements=["fingerprint"])
            )
            result = cast("CursorResult[Any]", self._session.execute(statement))
            written += int(result.rowcount)
        return written

    def count_prices(self) -> int:
        return int(self._session.scalar(select(func.count()).select_from(PriceRow)) or 0)

    def count_rejected(self) -> int:
        return int(self._session.scalar(select(func.count()).select_from(RejectedRow)) or 0)

    def _region_ids(self, names: set[str]) -> dict[str, int]:
        ordered = sorted(names)
        for chunk in batched(ordered, INSERT_CHUNK):
            self._session.execute(
                sqlite_insert(RegionRow)
                .values([{"name": name} for name in chunk])
                .on_conflict_do_nothing(index_elements=["name"])
            )
        result: dict[str, int] = {}
        for chunk in batched(ordered, LOOKUP_CHUNK):
            query = select(RegionRow.name, RegionRow.id).where(RegionRow.name.in_(chunk))
            result.update({name: row_id for name, row_id in self._session.execute(query)})
        return result

    def _station_ids(
        self, points: Sequence[PricePoint], region_ids: Mapping[str, int]
    ) -> dict[str, int]:
        first_seen: dict[str, PricePoint] = {}
        for point in points:
            first_seen.setdefault(point.station_code, point)
        codes = sorted(first_seen)
        for chunk in batched(codes, INSERT_CHUNK):
            self._session.execute(
                sqlite_insert(StationRow)
                .values(
                    [
                        {
                            "code": code,
                            "brand": first_seen[code].brand,
                            "address": first_seen[code].address,
                            "region_id": region_ids[first_seen[code].region],
                        }
                        for code in chunk
                    ]
                )
                .on_conflict_do_nothing(index_elements=["code"])
            )
        result: dict[str, int] = {}
        for chunk in batched(codes, LOOKUP_CHUNK):
            query = select(StationRow.code, StationRow.id).where(StationRow.code.in_(chunk))
            result.update({code: row_id for code, row_id in self._session.execute(query)})
        return result

    def _fuel_ids(self, codes: set[str]) -> dict[str, int]:
        query = select(FuelTypeRow.code, FuelTypeRow.id).where(FuelTypeRow.code.in_(sorted(codes)))
        result = {code: row_id for code, row_id in self._session.execute(query)}
        missing = sorted(codes - result.keys())
        if missing:
            raise StorageError(
                f"unknown fuel type in database: {', '.join(missing)} (run `fuelradar init-db`)"
            )
        return result
