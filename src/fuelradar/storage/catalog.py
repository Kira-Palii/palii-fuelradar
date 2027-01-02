"""Довідники АЗС і видів пального: створення, зміна й видалення адміністратором."""

from typing import Literal

from sqlalchemy import exists, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..services.read_models import StationRecord
from .models import FuelTypeRow, PriceRow, RegionRow, StationRow, SubscriptionRow

Deletion = Literal["deleted", "missing", "in_use"]


class SqlCatalog:
    def __init__(self, session: Session) -> None:
        self._session = session

    def create_station(
        self, code: str, brand: str, address: str, region: str
    ) -> StationRecord | None:
        """None, якщо АЗС із таким кодом уже є."""
        row = StationRow(code=code, brand=brand, address=address, region_id=self._region_id(region))
        self._session.add(row)
        try:
            self._session.commit()
        except IntegrityError:  # унікальність коду гарантує база, а не перевірка перед записом
            self._session.rollback()
            return None
        return StationRecord(row.id, code, brand, address, region)

    def update_station(
        self, station_id: int, brand: str, address: str, region: str
    ) -> StationRecord | None:
        row = self._session.get(StationRow, station_id)
        if row is None:
            return None
        row.brand, row.address, row.region_id = brand, address, self._region_id(region)
        self._session.commit()
        return StationRecord(row.id, row.code, brand, address, region)

    def delete_station(self, station_id: int) -> Deletion:
        """АЗС з історією цін або підписками не видаляється: історія важливіша."""
        row = self._session.get(StationRow, station_id)
        if row is None:
            return "missing"
        used = select(
            exists().where(PriceRow.station_id == station_id)
            | exists().where(SubscriptionRow.station_id == station_id)
        )
        return "in_use" if self._session.scalar(used) else self._delete(row)

    def delete_fuel_type(self, code: str) -> Deletion:
        row = self._session.scalars(select(FuelTypeRow).where(FuelTypeRow.code == code)).first()
        if row is None:
            return "missing"
        used = select(exists().where(PriceRow.fuel_type_id == row.id))
        return "in_use" if self._session.scalar(used) else self._delete(row)

    def _delete(self, row: StationRow | FuelTypeRow) -> Deletion:
        self._session.delete(row)
        self._session.commit()
        return "deleted"

    def _region_id(self, name: str) -> int:
        self._session.execute(
            sqlite_insert(RegionRow)
            .values(name=name)
            .on_conflict_do_nothing(index_elements=["name"])
        )
        return self._session.scalars(select(RegionRow.id).where(RegionRow.name == name)).one()
