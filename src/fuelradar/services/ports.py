"""Протоколи, які сервіси оголошують самі: від кого вони чекають дані і куди їх віддають."""

from collections.abc import Iterator, Mapping, Sequence
from typing import Any, Protocol

from ..domain.models import PricePoint


class Source(Protocol):
    """Будь-що, що віддає сирі записи цін для конвеєра."""

    name: str

    def read(self) -> Iterator[dict[str, Any]]: ...


class PriceSink(Protocol):
    """Куди конвеєр віддає результат: база даних або заглушка."""

    def save_batch(self, points: Sequence[PricePoint]) -> int:
        """Зберігає пакет і повертає, скільки записів справді нових (решта — дублікати)."""
        ...

    def reject(self, source: str, raw: Mapping[str, Any], reason: str) -> None:
        """Реєструє відхилений запис разом із причиною."""
        ...

    def flush(self) -> None:
        """Записує накопичене, що ще не потрапило в сховище (наприклад, відхилені записи)."""
        ...
