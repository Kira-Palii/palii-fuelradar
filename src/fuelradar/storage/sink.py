"""Приймач конвеєра, що пише у базу. Відхилені записи йдуть тією ж транзакцією, що й пачка."""

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from sqlalchemy.orm import Session, sessionmaker

from ..domain.models import PricePoint
from .db import session_scope
from .repository import RejectedItem, SqlPriceRepository, make_rejected


class BatchObserver(Protocol):
    """Що зробити з новими точками в тій самій транзакції, що й запис пачки."""

    def __call__(self, session: Session, inserted: Sequence[PricePoint]) -> None: ...


class SqlPriceSink:
    def __init__(
        self, factory: sessionmaker[Session], observer: BatchObserver | None = None
    ) -> None:
        self._factory = factory
        self._observer = observer
        self._pending: list[RejectedItem] = []

    def save_batch(self, points: Sequence[PricePoint]) -> int:
        """Одна пачка — одна транзакція: ціни, відхилені записи й спостереження разом."""
        with session_scope(self._factory) as session:
            repository = SqlPriceRepository(session)
            repository.add_rejected(self._pending)
            inserted = repository.add_points(points)
            if self._observer is not None and inserted:
                self._observer(session, inserted)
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
