"""Початкові дані довідника: види пального з пороговими цінами."""

from typing import Any, cast

from sqlalchemy import CursorResult
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .models import FuelTypeRow

# код, назва, порогова ціна в копійках за літр
DEFAULT_FUEL_TYPES: tuple[tuple[str, str, int], ...] = (
    ("A95", "А-95", 5800),
    ("A92", "А-92", 5500),
    ("DP", "Дизельне пальне", 5950),
    ("LPG", "Газ (LPG)", 3300),
)


def seed_fuel_types(session: Session) -> int:
    """Додає відсутні види пального; наявні (і змінені адміністратором пороги) не чіпає."""
    statement = (
        sqlite_insert(FuelTypeRow)
        .values([{"code": c, "name": n, "threshold_kop": t} for c, n, t in DEFAULT_FUEL_TYPES])
        .on_conflict_do_nothing(index_elements=["code"])
    )
    result = cast("CursorResult[Any]", session.execute(statement))
    return int(result.rowcount)
