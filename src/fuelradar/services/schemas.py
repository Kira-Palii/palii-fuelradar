"""Модель межі: сирий запис із джерела → перевірений PricePoint."""

from datetime import datetime
from typing import Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from ..domain.models import PricePoint
from ..domain.parsing import normalize_fuel, parse_price_kop, to_naive_utc


class PriceIn(BaseModel):
    """Один сирий запис ціни. Поле часу в джерелі називається ts."""

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

    station_code: str = Field(min_length=1)
    brand: str = ""
    address: str = ""
    region: str = Field(min_length=1)
    fuel: str = Field(min_length=1)
    price: str | int | float
    unit: str = "грн"
    collected_at: datetime = Field(alias="ts")

    @field_validator("brand", "address", "region")
    @classmethod
    def collapse_spaces(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("fuel")
    @classmethod
    def known_fuel(cls, value: str) -> str:
        code = normalize_fuel(value)
        if code is None:
            raise ValueError(f"unknown fuel: {value}")
        return code

    @model_validator(mode="after")
    def check_price(self) -> Self:
        parse_price_kop(self.price, self.unit)  # кине ValueError, якщо ціна некоректна
        return self

    def to_domain(self) -> PricePoint:
        return PricePoint(
            station_code=self.station_code,
            brand=self.brand,
            address=self.address,
            region=self.region,
            fuel_code=self.fuel,
            price_kop=parse_price_kop(self.price, self.unit),
            collected_at=to_naive_utc(self.collected_at),
        )


def describe_error(exc: ValidationError) -> str:
    """Короткий опис помилок валідації для таблиці відхилених записів."""
    parts = []
    for err in exc.errors():
        where = ".".join(str(item) for item in err["loc"]) or "record"
        parts.append(f"{where}: {err['msg']}")
    return "; ".join(parts)
