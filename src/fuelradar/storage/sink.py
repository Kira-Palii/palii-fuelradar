"""Приймач конвеєра, що пише у базу. Відхилені записи йдуть тією ж транзакцією, що й пачка."""

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from ..domain.models import PricePoint
from .db import session_scope
from .repository import RejectedItem, SqlPriceRepository, make_rejected


class SqlPriceSink:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory
        self._pending: list[RejectedItem] = []

    def save_batch(self, points: Sequence[PricePoint]) -> int:
        """Одна пачка — одна транзакція. Повертає кількість нових рядків."""
        with session_scope(self._factory) as session:
            repository = SqlPriceRepository(session)
            repository.add_rejected(self._pending)
            inserted = repository.add_points(points)
        self._pending.clear()
        return len(inserted)

    def reject(self, source: str, raw: Mapping[str, Any], reason: str) -> None:
        self._pending.append(make_rejected(source, raw, reason))

    def flush(self) -> None:
        """Записує відхилені записи, що лишилися після останньої пачки."""
        if not self._pending:
            return
        with session_scope(self._factory) as session:
            SqlPriceRepository(session).add_rejected(self._pending)
        self._pending.clear()
