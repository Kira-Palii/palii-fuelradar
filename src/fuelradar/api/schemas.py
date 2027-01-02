"""Схеми HTTP-рівня: що API приймає й що віддає. Не плутати з доменними моделями й таблицями."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..services.read_models import (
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


def uah(kop: float) -> float:
    """У базі ціни в копійках, а клієнт бачить гривні з точністю до копійки."""
    return round(kop / 100, 2)


class Page[T](BaseModel):
    """Сторінка результатів разом із загальною кількістю за тими самими умовами."""

    items: list[T]
    total: int
    page: int
    page_size: int


class StationOut(BaseModel):
    id: int
    code: str
    brand: str
    address: str
    region: str

    @classmethod
    def of(cls, record: StationRecord) -> Self:
        return cls(
            id=record.id,
            code=record.code,
            brand=record.brand,
            address=record.address,
            region=record.region,
        )


class StationUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    brand: str = Field(min_length=1, max_length=100)
    address: str = Field(min_length=1, max_length=200)
    region: str = Field(min_length=1, max_length=100)


class StationCreate(StationUpdate):
    code: str = Field(pattern=r"^[A-Za-z0-9-]{1,32}$", description="наприклад UA-09-001")


class FuelTypeOut(BaseModel):
    code: str
    name: str
    threshold_uah: float

    @classmethod
    def of(cls, record: FuelTypeRecord) -> Self:
        return cls(code=record.code, name=record.name, threshold_uah=uah(record.threshold_kop))


class FuelTypeCreate(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9]{1,16}$", description="латиницею, наприклад E10")
    name: str = Field(min_length=1, max_length=100)
    threshold_uah: float = Field(gt=0, le=200, description="порогова ціна, грн за літр")

    @field_validator("code")
    @classmethod
    def upper(cls, value: str) -> str:
        return value.upper()

    @field_validator("name")
    @classmethod
    def strip(cls, value: str) -> str:
        return value.strip()

    @property
    def threshold_kop(self) -> int:
        return round(self.threshold_uah * 100)


class FuelTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    threshold_uah: float | None = Field(default=None, gt=0, le=200)

    @model_validator(mode="after")
    def something_to_change(self) -> Self:
        if self.name is None and self.threshold_uah is None:
            raise ValueError("вкажіть name або threshold_uah")
        return self

    @property
    def threshold_kop(self) -> int | None:
        return None if self.threshold_uah is None else round(self.threshold_uah * 100)


class CurrentPriceOut(BaseModel):
    station: StationOut
    fuel_type: str
    price_uah: float
    collected_at: datetime

    @classmethod
    def of(cls, record: CurrentPriceRecord) -> Self:
        return cls(
            station=StationOut.of(record.station),
            fuel_type=record.fuel_code,
            price_uah=uah(record.price_kop),
            collected_at=record.collected_at,
        )


class PeriodOut(BaseModel):
    period: str
    avg_uah: float
    min_uah: float
    max_uah: float
    measurements: int

    @classmethod
    def of(cls, record: PricePeriodRecord) -> Self:
        return cls(
            period=record.period,
            avg_uah=uah(record.avg_kop),
            min_uah=uah(record.min_kop),
            max_uah=uah(record.max_kop),
            measurements=record.measurements,
        )


class PriceHistoryOut(BaseModel):
    station: StationOut
    fuel_type: str
    agg: str
    items: list[PeriodOut]


class ObservationOut(BaseModel):
    id: int
    station: StationOut
    fuel_type: str
    status: str
    opened_at: datetime
    closed_at: datetime | None
    max_price_uah: float
    duration_s: int | None

    @classmethod
    def of(cls, record: ObservationRecord) -> Self:
        return cls(
            id=record.id,
            station=StationOut.of(record.station),
            fuel_type=record.fuel_code,
            status=record.status,
            opened_at=record.opened_at,
            closed_at=record.closed_at,
            max_price_uah=uah(record.max_price_kop),
            duration_s=record.duration_s,
        )


class SubscriptionCreate(BaseModel):
    station_id: int = Field(ge=1)


class SubscriptionOut(BaseModel):
    id: int
    station: StationOut
    created_at: datetime

    @classmethod
    def of(cls, record: SubscriptionRecord) -> Self:
        return cls(
            id=record.id, station=StationOut.of(record.station), created_at=record.created_at
        )


class NotificationOut(BaseModel):
    id: int
    created_at: datetime
    observation: ObservationOut

    @classmethod
    def of(cls, record: NotificationRecord) -> Self:
        return cls(
            id=record.id,
            created_at=record.created_at,
            observation=ObservationOut.of(record.observation),
        )


class ExceedanceOut(BaseModel):
    region: str
    fuel_type: str
    days: int

    @classmethod
    def of(cls, record: ExceedanceRecord) -> Self:
        return cls(region=record.region, fuel_type=record.fuel_code, days=record.days)


class SeasonOut(BaseModel):
    month: int
    avg_uah: float
    measurements: int

    @classmethod
    def of(cls, record: SeasonRecord) -> Self:
        return cls(
            month=record.month, avg_uah=uah(record.avg_kop), measurements=record.measurements
        )


class ComparisonOut(BaseModel):
    name: str
    avg_uah: float
    min_uah: float
    max_uah: float
    measurements: int

    @classmethod
    def of(cls, record: ComparisonRecord) -> Self:
        return cls(
            name=record.name,
            avg_uah=uah(record.avg_kop),
            min_uah=uah(record.min_kop),
            max_uah=uah(record.max_kop),
            measurements=record.measurements,
        )


class UserCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100, description="ім'я користувача")


class PriceCreate(BaseModel):
    station_id: int = Field(ge=1)
    fuel_type: str = Field(min_length=1, description="вид пального: A95, A92, DP, LPG")
    price_uah: float = Field(ge=10, le=200, description="ціна, грн за літр")
    collected_at: datetime | None = Field(
        default=None, description="час вимірювання; якщо не вказано — поточний (UTC)"
    )

    @property
    def price_kop(self) -> int:
        return round(self.price_uah * 100)


class PriceRecordedOut(BaseModel):
    created: bool = Field(description="false — таке вимірювання вже було, дубль не створено")
    observations_opened: int
    observations_closed: int


class UserOut(BaseModel):
    id: int
    name: str
    role: str

    @classmethod
    def of(cls, record: UserRecord) -> Self:
        return cls(id=record.id, name=record.name, role=record.role)


class RegisteredOut(UserOut):
    token: str = Field(description="показується один раз: у базі лежить лише його відбиток")
