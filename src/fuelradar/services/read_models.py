"""Моделі читання: те, що віддають запити сховища API. Дані з ідентифікаторами, але без SQL."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class StationRecord:
    id: int
    code: str
    brand: str
    address: str
    region: str


@dataclass(frozen=True, slots=True)
class FuelTypeRecord:
    code: str
    name: str
    threshold_kop: int


@dataclass(frozen=True, slots=True)
class CurrentPriceRecord:
    station: StationRecord
    fuel_code: str
    price_kop: int
    collected_at: datetime


@dataclass(frozen=True, slots=True)
class PricePeriodRecord:
    period: str
    avg_kop: float
    min_kop: int
    max_kop: int
    measurements: int


@dataclass(frozen=True, slots=True)
class ObservationRecord:
    id: int
    station: StationRecord
    fuel_code: str
    status: str
    opened_at: datetime
    closed_at: datetime | None
    max_price_kop: int
    duration_s: int | None


@dataclass(frozen=True, slots=True)
class ExceedanceRecord:
    region: str
    fuel_code: str
    days: int


@dataclass(frozen=True, slots=True)
class SeasonRecord:
    month: int
    avg_kop: float
    measurements: int


@dataclass(frozen=True, slots=True)
class ComparisonRecord:
    name: str
    avg_kop: float
    min_kop: int
    max_kop: int
    measurements: int


@dataclass(frozen=True, slots=True)
class UserRecord:
    id: int
    name: str
    role: str


@dataclass(frozen=True, slots=True)
class SubscriptionRecord:
    id: int
    station: StationRecord
    created_at: datetime


@dataclass(frozen=True, slots=True)
class NotificationRecord:
    id: int
    created_at: datetime
    observation: ObservationRecord
