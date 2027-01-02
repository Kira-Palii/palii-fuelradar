"""Протоколи, які сервіси оголошують самі: від кого вони чекають дані і куди їх віддають."""

from collections.abc import Collection, Iterator, Mapping, Sequence
from datetime import datetime
from typing import Any, Literal, Protocol

from ..domain.models import PricePoint
from ..domain.observation import Observation, Pair
from .read_models import (
    ComparisonRecord,
    CurrentPriceRecord,
    ExceedanceRecord,
    FuelTypeRecord,
    NotificationRecord,
    ObservationRecord,
    PricePeriodRecord,
    SeasonRecord,
    StationRecord,
    SubscriptionRecord,
    UserRecord,
)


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


class PriceQueries(Protocol):
    """Запити читання, потрібні API: довідники, ціни, журнал і аналітика."""

    def count_prices(self) -> int: ...

    def get_station(self, station_id: int) -> StationRecord | None: ...

    def list_stations(
        self, region: str | None, fuel_code: str | None, limit: int, offset: int
    ) -> list[StationRecord]: ...

    def count_stations(self, region: str | None, fuel_code: str | None) -> int: ...

    def list_fuel_types(self) -> list[FuelTypeRecord]: ...

    def get_fuel_type(self, code: str) -> FuelTypeRecord | None: ...

    def price_history(
        self,
        station_id: int,
        fuel_code: str,
        start: datetime | None,
        end: datetime | None,
        agg: str,
        limit: int,
    ) -> list[PricePeriodRecord]:
        """Середні ціни за добу ('day') або місяць ('month'); end не входить у період."""
        ...

    def current_prices(
        self, region: str | None, fuel_code: str | None, limit: int, offset: int
    ) -> list[CurrentPriceRecord]: ...

    def count_current_prices(self, region: str | None, fuel_code: str | None) -> int: ...

    def list_observations(
        self,
        status: str | None,
        station_id: int | None,
        fuel_code: str | None,
        limit: int,
        offset: int,
    ) -> list[ObservationRecord]: ...

    def count_observations(
        self, status: str | None, station_id: int | None, fuel_code: str | None
    ) -> int: ...

    def exceedance_days(
        self, year: int, region: str | None, fuel_code: str | None, station_id: int | None
    ) -> list[ExceedanceRecord]: ...

    def seasonal(self, fuel_code: str, region: str | None) -> list[SeasonRecord]: ...

    def compare(self, by: str, fuel_code: str, limit: int) -> list[ComparisonRecord]: ...


class AccountStore(Protocol):
    """Користувачі, підписки, сповіщення та довідник пального, який веде адміністратор."""

    def user_by_token_hash(self, token_hash: str) -> UserRecord | None: ...

    def create_user(self, name: str, token_hash: str, role: str) -> UserRecord: ...

    def add_subscription(self, user_id: int, station_id: int) -> SubscriptionRecord | None:
        """None, якщо така підписка вже є."""
        ...

    def list_subscriptions(self, user_id: int) -> list[SubscriptionRecord]: ...

    def delete_subscription(self, user_id: int, subscription_id: int) -> bool: ...

    def list_notifications(
        self, user_id: int, limit: int, offset: int
    ) -> list[NotificationRecord]: ...

    def count_notifications(self, user_id: int) -> int: ...

    def create_fuel_type(self, code: str, name: str, threshold_kop: int) -> FuelTypeRecord | None:
        """None, якщо такий вид пального вже є."""
        ...

    def update_fuel_type(
        self, code: str, name: str | None, threshold_kop: int | None
    ) -> FuelTypeRecord | None:
        """None, якщо такого виду пального немає."""
        ...


class CatalogStore(Protocol):
    """Довідники АЗС і пального, які веде адміністратор."""

    def create_station(
        self, code: str, brand: str, address: str, region: str
    ) -> StationRecord | None:
        """None, якщо АЗС із таким кодом уже є."""
        ...

    def update_station(
        self, station_id: int, brand: str, address: str, region: str
    ) -> StationRecord | None:
        """None, якщо такої АЗС немає."""
        ...

    def delete_station(self, station_id: int) -> Literal["deleted", "missing", "in_use"]: ...

    def delete_fuel_type(self, code: str) -> Literal["deleted", "missing", "in_use"]: ...
