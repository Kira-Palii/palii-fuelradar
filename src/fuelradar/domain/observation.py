"""Ключова операція: правила відкриття, оновлення й закриття спостереження.

Чисті функції без бази даних: усе, що треба знати про правила, видно в одному місці.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum

from .models import PricePoint

CLOSE_AFTER = 2  # скільки вимірювань поспіль у межах норми закривають спостереження

Pair = tuple[str, str]  # (код АЗС, код пального)


class Event(Enum):
    NONE = "none"  # спостереження немає і не з'явилося
    OPENED = "opened"  # перше вимірювання понад норму
    UPDATED = "updated"  # ще одне перевищення: максимум оновлено, лічильник норми скинуто
    COOLING = "cooling"  # вимірювання в нормі, але спостереження ще не закрито
    CLOSED = "closed"  # друге вимірювання в нормі поспіль


@dataclass(frozen=True, slots=True)
class Observation:
    """Цінова аномалія для пари «АЗС + пальне»: від першого перевищення до повернення в норму."""

    station_code: str
    fuel_code: str
    opened_at: datetime
    max_price_kop: int
    normal_streak: int = 0
    closed_at: datetime | None = None

    @property
    def pair(self) -> Pair:
        return self.station_code, self.fuel_code

    @property
    def is_open(self) -> bool:
        return self.closed_at is None

    @property
    def duration_s(self) -> int | None:
        """Тривалість у секундах; відома лише після закриття."""
        if self.closed_at is None:
            return None
        return int((self.closed_at - self.opened_at).total_seconds())


def advance(
    current: Observation | None, point: PricePoint, threshold_kop: int
) -> tuple[Observation | None, Event]:
    """Один крок: нове вимірювання → нова стадія спостереження.

    current — відкрите спостереження цієї пари (або None). Перевищенням вважається
    ціна, строго більша за поріг.
    """
    exceeded = point.price_kop > threshold_kop
    if current is None:
        if not exceeded:
            return None, Event.NONE
        opened = Observation(
            station_code=point.station_code,
            fuel_code=point.fuel_code,
            opened_at=point.collected_at,
            max_price_kop=point.price_kop,
        )
        return opened, Event.OPENED
    if exceeded:
        updated = replace(
            current,
            max_price_kop=max(current.max_price_kop, point.price_kop),
            normal_streak=0,
        )
        return updated, Event.UPDATED
    streak = current.normal_streak + 1
    if streak >= CLOSE_AFTER:
        closed = replace(current, normal_streak=streak, closed_at=point.collected_at)
        return closed, Event.CLOSED
    return replace(current, normal_streak=streak), Event.COOLING
