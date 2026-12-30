"""Сховище спостережень: зберігає й читає доменні Observation, не показуючи таблиць назовні."""

from collections.abc import Collection, Iterator
from itertools import batched

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..domain.models import PricePoint
from ..domain.observation import Observation, Pair
from .models import FuelTypeRow, ObservationRow, PriceRow, RegionRow, StationRow

LOOKUP_CHUNK = 500


class SqlObservationStore:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._station_ids: dict[str, int] = {}
        self._fuel_ids: dict[str, int] = {}

    def thresholds(self) -> dict[str, int]:
        query = select(FuelTypeRow.code, FuelTypeRow.threshold_kop)
        return {code: threshold for code, threshold in self._session.execute(query)}

    def open_observations(self, pairs: Collection[Pair]) -> dict[Pair, Observation]:
        wanted = set(pairs)
        result: dict[Pair, Observation] = {}
        for chunk in batched(sorted({station for station, _ in wanted}), LOOKUP_CHUNK):
            query = (
                select(ObservationRow, StationRow.code, FuelTypeRow.code)
                .join(StationRow, StationRow.id == ObservationRow.station_id)
                .join(FuelTypeRow, FuelTypeRow.id == ObservationRow.fuel_type_id)
                .where(ObservationRow.status == "open", StationRow.code.in_(chunk))
            )
            for row, station_code, fuel_code in self._session.execute(query):
                if (station_code, fuel_code) in wanted:
                    result[(station_code, fuel_code)] = Observation(
                        station_code=station_code,
                        fuel_code=fuel_code,
                        opened_at=row.opened_at,
                        max_price_kop=row.max_price_kop,
                        normal_streak=row.normal_streak,
                    )
        return result

    def save(self, observation: Observation) -> None:
        station_id = self._station_id(observation.station_code)
        fuel_id = self._fuel_id(observation.fuel_code)
        row = self._session.scalars(
            select(ObservationRow).where(
                ObservationRow.station_id == station_id,
                ObservationRow.fuel_type_id == fuel_id,
                ObservationRow.status == "open",
            )
        ).first()
        if row is None:
            row = ObservationRow(
                station_id=station_id,
                fuel_type_id=fuel_id,
                opened_at=observation.opened_at,
                max_price_kop=observation.max_price_kop,
            )
            self._session.add(row)
        row.status = "open" if observation.is_open else "closed"
        row.max_price_kop = observation.max_price_kop
        row.normal_streak = observation.normal_streak
        row.closed_at = observation.closed_at
        row.duration_s = observation.duration_s
        self._session.flush()

    def clear(self) -> None:
        self._session.execute(delete(ObservationRow))

    def history(self) -> Iterator[PricePoint]:
        stations = self._session.execute(
            select(
                StationRow.id, StationRow.code, StationRow.brand, StationRow.address, RegionRow.name
            )
            .join(RegionRow, RegionRow.id == StationRow.region_id)
            .order_by(StationRow.id)
        ).all()
        for station_id, code, brand, address, region in stations:
            rows = self._session.execute(
                select(FuelTypeRow.code, PriceRow.price_kop, PriceRow.collected_at)
                .select_from(PriceRow)
                .join(FuelTypeRow, FuelTypeRow.id == PriceRow.fuel_type_id)
                .where(PriceRow.station_id == station_id)
                .order_by(PriceRow.fuel_type_id, PriceRow.collected_at)
            ).all()
            for fuel_code, price_kop, collected_at in rows:
                yield PricePoint(
                    station_code=code,
                    brand=brand,
                    address=address,
                    region=region,
                    fuel_code=fuel_code,
                    price_kop=price_kop,
                    collected_at=collected_at,
                )

    def _station_id(self, code: str) -> int:
        if code not in self._station_ids:
            self._station_ids[code] = self._session.scalars(
                select(StationRow.id).where(StationRow.code == code)
            ).one()
        return self._station_ids[code]

    def _fuel_id(self, code: str) -> int:
        if code not in self._fuel_ids:
            self._fuel_ids[code] = self._session.scalars(
                select(FuelTypeRow.id).where(FuelTypeRow.code == code)
            ).one()
        return self._fuel_ids[code]
