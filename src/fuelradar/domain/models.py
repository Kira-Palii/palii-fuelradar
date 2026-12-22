"""Модель предметної області: одне вимірювання ціни. Нічого не знає про джерела й БД."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class PricePoint:
    """Ціна на один вид пального на одній АЗС у момент часу (UTC, без пояса)."""

    station_code: str
    brand: str
    address: str
    region: str
    fuel_code: str
    price_kop: int
    collected_at: datetime

    def __post_init__(self) -> None:
        if not self.station_code.strip():
            raise ValueError("station_code must not be empty")
        if not self.region.strip():
            raise ValueError("region must not be empty")
        if not self.fuel_code.strip():
            raise ValueError("fuel_code must not be empty")
        if self.price_kop <= 0:
            raise ValueError("price_kop must be positive")
        if self.collected_at.tzinfo is not None:
            raise ValueError("collected_at must be naive UTC")

    @property
    def key(self) -> tuple[str, str, datetime]:
        """Природний ключ запису: АЗС + пальне + момент часу."""
        return self.station_code, self.fuel_code, self.collected_at

    @property
    def price_uah(self) -> float:
        return self.price_kop / 100
