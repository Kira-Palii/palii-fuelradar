"""Запити читання для API. Уся агрегація виконується в SQL, а не в Python."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, desc, exists, func, select
from sqlalchemy.orm import Session

from ..services.read_models import (
    ComparisonRecord,
    CurrentPriceRecord,
    ExceedanceRecord,
    FuelTypeRecord,
    ObservationRecord,
    PricePeriodRecord,
    SeasonRecord,
    StationRecord,
)
from .models import FuelTypeRow, ObservationRow, PriceRow, RegionRow, StationRow

PERIOD_FORMATS = {"day": "%Y-%m-%d", "month": "%Y-%m"}


def station_record(row: Sequence[Any]) -> StationRecord:
    station_id, code, brand, address, region = row
    return StationRecord(id=station_id, code=code, brand=brand, address=address, region=region)


def observation_select() -> Any:
    return (
        select(
            ObservationRow.id,
            StationRow.id,
            StationRow.code,
            StationRow.brand,
            StationRow.address,
            RegionRow.name,
            FuelTypeRow.code,
            ObservationRow.status,
            ObservationRow.opened_at,
            ObservationRow.closed_at,
            ObservationRow.max_price_kop,
            ObservationRow.duration_s,
        )
        .select_from(ObservationRow)
        .join(StationRow, StationRow.id == ObservationRow.station_id)
        .join(RegionRow, RegionRow.id == StationRow.region_id)
        .join(FuelTypeRow, FuelTypeRow.id == ObservationRow.fuel_type_id)
    )


def observation_record(row: Sequence[Any]) -> ObservationRecord:
    (
        observation_id,
        station_id,
        code,
        brand,
        address,
        region,
        fuel_code,
        status,
        opened_at,
        closed_at,
        max_price_kop,
        duration_s,
    ) = row
    return ObservationRecord(
        id=observation_id,
        station=StationRecord(station_id, code, brand, address, region),
        fuel_code=fuel_code,
        status=status,
        opened_at=opened_at,
        closed_at=closed_at,
        max_price_kop=max_price_kop,
        duration_s=duration_s,
    )


def _station_filters(region: str | None, fuel_code: str | None) -> list[ColumnElement[bool]]:
    """Умови відбору АЗС, спільні для вибірки й підрахунку: total не має брехати."""
    conditions: list[ColumnElement[bool]] = []
    if region is not None:
        conditions.append(RegionRow.name == region)
    if fuel_code is not None:
        has_fuel = (
            select(1)
            .select_from(PriceRow)
            .join(FuelTypeRow, FuelTypeRow.id == PriceRow.fuel_type_id)
            .where(PriceRow.station_id == StationRow.id, FuelTypeRow.code == fuel_code)
        )
        conditions.append(exists(has_fuel))
    return conditions


def _observation_filters(
    status: str | None, station_id: int | None, fuel_code: str | None
) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if status is not None:
        conditions.append(ObservationRow.status == status)
    if station_id is not None:
        conditions.append(ObservationRow.station_id == station_id)
    if fuel_code is not None:
        conditions.append(FuelTypeRow.code == fuel_code)
    return conditions


def _newest_prices() -> Any:
    """Підзапит: час останнього вимірювання для кожної пари «АЗС + пальне»."""
    return (
        select(
            PriceRow.station_id.label("station_id"),
            PriceRow.fuel_type_id.label("fuel_type_id"),
            func.max(PriceRow.collected_at).label("newest"),
        )
        .group_by(PriceRow.station_id, PriceRow.fuel_type_id)
        .subquery()
    )


def _current_select(region: str | None, fuel_code: str | None, columns: Any) -> Any:
    newest = _newest_prices()
    query = (
        select(*columns)
        .select_from(newest)
        .join(
            PriceRow,
            and_(
                PriceRow.station_id == newest.c.station_id,
                PriceRow.fuel_type_id == newest.c.fuel_type_id,
                PriceRow.collected_at == newest.c.newest,
            ),
        )
        .join(StationRow, StationRow.id == PriceRow.station_id)
        .join(RegionRow, RegionRow.id == StationRow.region_id)
        .join(FuelTypeRow, FuelTypeRow.id == PriceRow.fuel_type_id)
    )
    if region is not None:
        query = query.where(RegionRow.name == region)
    if fuel_code is not None:
        query = query.where(FuelTypeRow.code == fuel_code)
    return query


class SqlPriceQueries:
    def __init__(self, session: Session) -> None:
        self._session = session

    def count_prices(self) -> int:
        return int(self._session.scalar(select(func.count()).select_from(PriceRow)) or 0)

    def get_station(self, station_id: int) -> StationRecord | None:
        row = self._session.execute(
            select(
                StationRow.id, StationRow.code, StationRow.brand, StationRow.address, RegionRow.name
            )
            .join(RegionRow, RegionRow.id == StationRow.region_id)
            .where(StationRow.id == station_id)
        ).first()
        return None if row is None else station_record(row)

    def list_stations(
        self, region: str | None, fuel_code: str | None, limit: int, offset: int
    ) -> list[StationRecord]:
        query = (
            select(
                StationRow.id, StationRow.code, StationRow.brand, StationRow.address, RegionRow.name
            )
            .join(RegionRow, RegionRow.id == StationRow.region_id)
            .where(*_station_filters(region, fuel_code))
            .order_by(StationRow.id)  # без сортування сторінки могли б перетинатися
            .limit(limit)
            .offset(offset)
        )
        return [station_record(row) for row in self._session.execute(query)]

    def count_stations(self, region: str | None, fuel_code: str | None) -> int:
        query = (
            select(func.count())
            .select_from(StationRow)
            .join(RegionRow, RegionRow.id == StationRow.region_id)
            .where(*_station_filters(region, fuel_code))
        )
        return int(self._session.scalar(query) or 0)

    def list_fuel_types(self) -> list[FuelTypeRecord]:
        query = select(FuelTypeRow.code, FuelTypeRow.name, FuelTypeRow.threshold_kop).order_by(
            FuelTypeRow.id
        )
        return [
            FuelTypeRecord(code, name, threshold)
            for code, name, threshold in self._session.execute(query)
        ]

    def get_fuel_type(self, code: str) -> FuelTypeRecord | None:
        row = self._session.execute(
            select(FuelTypeRow.code, FuelTypeRow.name, FuelTypeRow.threshold_kop).where(
                FuelTypeRow.code == code
            )
        ).first()
        return None if row is None else FuelTypeRecord(*row)

    def price_history(
        self,
        station_id: int,
        fuel_code: str,
        start: datetime | None,
        end: datetime | None,
        agg: str,
        limit: int,
    ) -> list[PricePeriodRecord]:
        bucket = func.strftime(PERIOD_FORMATS[agg], PriceRow.collected_at)
        fuel_id = select(FuelTypeRow.id).where(FuelTypeRow.code == fuel_code).scalar_subquery()
        query = (
            select(
                bucket.label("period"),
                func.avg(PriceRow.price_kop),
                func.min(PriceRow.price_kop),
                func.max(PriceRow.price_kop),
                func.count(),
            )
            .where(PriceRow.station_id == station_id, PriceRow.fuel_type_id == fuel_id)
            .group_by(bucket)
            .order_by(bucket)
            .limit(limit)
        )
        if start is not None:
            query = query.where(PriceRow.collected_at >= start)
        if end is not None:
            query = query.where(PriceRow.collected_at < end)
        return [
            PricePeriodRecord(period, float(avg), low, high, count)
            for period, avg, low, high, count in self._session.execute(query)
        ]

    def current_prices(
        self, region: str | None, fuel_code: str | None, limit: int, offset: int
    ) -> list[CurrentPriceRecord]:
        columns = (
            StationRow.id,
            StationRow.code,
            StationRow.brand,
            StationRow.address,
            RegionRow.name,
            FuelTypeRow.code,
            PriceRow.price_kop,
            PriceRow.collected_at,
        )
        query = (
            _current_select(region, fuel_code, columns)
            .order_by(StationRow.id, FuelTypeRow.id)
            .limit(limit)
            .offset(offset)
        )
        return [
            CurrentPriceRecord(
                station=StationRecord(sid, code, brand, address, region_name),
                fuel_code=fuel,
                price_kop=price,
                collected_at=at,
            )
            for sid, code, brand, address, region_name, fuel, price, at in self._session.execute(
                query
            )
        ]

    def count_current_prices(self, region: str | None, fuel_code: str | None) -> int:
        query = _current_select(region, fuel_code, [func.count()])
        return int(self._session.scalar(query) or 0)

    def list_observations(
        self,
        status: str | None,
        station_id: int | None,
        fuel_code: str | None,
        limit: int,
        offset: int,
    ) -> list[ObservationRecord]:
        query = (
            observation_select()
            .where(*_observation_filters(status, station_id, fuel_code))
            .order_by(desc(ObservationRow.opened_at), desc(ObservationRow.id))
            .limit(limit)
            .offset(offset)
        )
        return [observation_record(row) for row in self._session.execute(query)]

    def count_observations(
        self, status: str | None, station_id: int | None, fuel_code: str | None
    ) -> int:
        query = (
            select(func.count())
            .select_from(ObservationRow)
            .join(FuelTypeRow, FuelTypeRow.id == ObservationRow.fuel_type_id)
            .where(*_observation_filters(status, station_id, fuel_code))
        )
        return int(self._session.scalar(query) or 0)

    def exceedance_days(
        self, year: int, region: str | None, fuel_code: str | None, station_id: int | None
    ) -> list[ExceedanceRecord]:
        days = func.count(func.distinct(func.date(PriceRow.collected_at)))
        query = (
            select(RegionRow.name, FuelTypeRow.code, days.label("days"))
            .select_from(PriceRow)
            .join(StationRow, StationRow.id == PriceRow.station_id)
            .join(RegionRow, RegionRow.id == StationRow.region_id)
            .join(FuelTypeRow, FuelTypeRow.id == PriceRow.fuel_type_id)
            .where(
                PriceRow.price_kop > FuelTypeRow.threshold_kop,
                PriceRow.collected_at >= datetime(year, 1, 1),
                PriceRow.collected_at < datetime(year + 1, 1, 1),
            )
            .group_by(RegionRow.name, FuelTypeRow.code)
            .order_by(desc("days"), RegionRow.name, FuelTypeRow.code)
        )
        if region is not None:
            query = query.where(RegionRow.name == region)
        if fuel_code is not None:
            query = query.where(FuelTypeRow.code == fuel_code)
        if station_id is not None:
            query = query.where(PriceRow.station_id == station_id)
        return [
            ExceedanceRecord(name, code, count)
            for name, code, count in self._session.execute(query)
        ]

    def seasonal(self, fuel_code: str, region: str | None) -> list[SeasonRecord]:
        month = func.strftime("%m", PriceRow.collected_at)
        query = (
            select(month.label("month"), func.avg(PriceRow.price_kop), func.count())
            .select_from(PriceRow)
            .join(FuelTypeRow, FuelTypeRow.id == PriceRow.fuel_type_id)
            .where(FuelTypeRow.code == fuel_code)
            .group_by(month)
            .order_by(month)
        )
        if region is not None:
            query = (
                query.join(StationRow, StationRow.id == PriceRow.station_id)
                .join(RegionRow, RegionRow.id == StationRow.region_id)
                .where(RegionRow.name == region)
            )
        return [
            SeasonRecord(int(number), float(avg), count)
            for number, avg, count in self._session.execute(query)
        ]

    def compare(self, by: str, fuel_code: str, limit: int) -> list[ComparisonRecord]:
        name = StationRow.code if by == "station" else RegionRow.name
        average = func.avg(PriceRow.price_kop)
        query = (
            select(
                name.label("name"),
                average.label("average"),
                func.min(PriceRow.price_kop),
                func.max(PriceRow.price_kop),
                func.count(),
            )
            .select_from(PriceRow)
            .join(StationRow, StationRow.id == PriceRow.station_id)
            .join(RegionRow, RegionRow.id == StationRow.region_id)
            .join(FuelTypeRow, FuelTypeRow.id == PriceRow.fuel_type_id)
            .where(FuelTypeRow.code == fuel_code)
            .group_by(name)
            .order_by(desc("average"), name)
            .limit(limit)
        )
        return [
            ComparisonRecord(label, float(avg), low, high, count)
            for label, avg, low, high, count in self._session.execute(query)
        ]
