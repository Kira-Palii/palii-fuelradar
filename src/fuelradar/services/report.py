"""Звіт для командного рядка: порівняння областей і доби перевищення норми."""

from dataclasses import dataclass

from .ports import PriceQueries
from .read_models import ComparisonRecord

MAX_REGIONS = 100


@dataclass(frozen=True, slots=True)
class RegionLine:
    region: str
    avg_uah: float
    min_uah: float
    max_uah: float
    measurements: int
    exceedance_days: int


def build_report(queries: PriceQueries, fuel_code: str, year: int) -> list[RegionLine]:
    """Рядок на область, від найдорожчої. Агрегація виконується в базі."""
    days = {
        record.region: record.days
        for record in queries.exceedance_days(year, None, fuel_code, None)
    }

    def line(record: ComparisonRecord) -> RegionLine:
        return RegionLine(
            region=record.name,
            avg_uah=round(record.avg_kop / 100, 2),
            min_uah=record.min_kop / 100,
            max_uah=record.max_kop / 100,
            measurements=record.measurements,
            exceedance_days=days.get(record.name, 0),
        )

    return [line(record) for record in queries.compare("region", fuel_code, MAX_REGIONS)]
