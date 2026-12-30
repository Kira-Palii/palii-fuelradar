"""Протоколи, які сервіси оголошують самі: від кого вони чекають дані і куди їх віддають."""

from collections.abc import Collection, Iterator, Mapping, Sequence
from typing import Any, Protocol

from ..domain.models import PricePoint
from ..domain.observation import Observation, Pair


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


class ObservationStore(Protocol):
    """Де служба спостережень зберігає свої дані."""

    def thresholds(self) -> Mapping[str, int]:
        """Порогові ціни: код пального → копійки за літр."""
        ...

    def open_observations(self, pairs: Collection[Pair]) -> dict[Pair, Observation]:
        """Відкриті спостереження для вказаних пар."""
        ...

    def save(self, observation: Observation) -> None:
        """Зберігає стан: оновлює відкрите спостереження пари або створює новий запис."""
        ...

    def clear(self) -> None:
        """Видаляє всі спостереження (перед повним перерахунком)."""
        ...

    def history(self) -> Iterator[PricePoint]:
        """Усі вимірювання, згруповані за парою й упорядковані за часом."""
        ...
