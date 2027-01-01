"""Користувачі, підписки, сповіщення й довідник пального, який веде адміністратор."""

from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import CursorResult, delete, desc, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from ..domain.observation import Observation
from ..services.read_models import (
    FuelTypeRecord,
    NotificationRecord,
    StationRecord,
    SubscriptionRecord,
    UserRecord,
)
from .models import (
    FuelTypeRow,
    NotificationRow,
    ObservationRow,
    RegionRow,
    StationRow,
    SubscriptionRow,
    UserRow,
)
from .queries import observation_record, observation_select


def _fuel_record(row: FuelTypeRow) -> FuelTypeRecord:
    return FuelTypeRecord(row.code, row.name, row.threshold_kop)


class SqlAccounts:
    """Методи запису для API самі фіксують транзакцію; notify_opened — ні: він працює
    всередині транзакції конвеєра."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def user_by_token_hash(self, token_hash: str) -> UserRecord | None:
        row = self._session.scalars(select(UserRow).where(UserRow.token == token_hash)).first()
        return None if row is None else UserRecord(row.id, row.name, row.role)

    def create_user(self, name: str, token_hash: str, role: str) -> UserRecord:
        row = UserRow(name=name, token=token_hash, role=role)
        self._session.add(row)
        self._session.commit()
        return UserRecord(row.id, row.name, row.role)

    def ensure_admin(self, token_hash: str) -> None:
        """Створює адміністратора з наперед відомим токеном, якщо його ще немає."""
        if self.user_by_token_hash(token_hash) is None:
            self.create_user("admin", token_hash, "admin")

    def add_subscription(self, user_id: int, station_id: int) -> SubscriptionRecord | None:
        exists = self._session.scalar(
            select(SubscriptionRow.id).where(
                SubscriptionRow.user_id == user_id, SubscriptionRow.station_id == station_id
            )
        )
        if exists is not None:
            return None
        row = SubscriptionRow(user_id=user_id, station_id=station_id)
        self._session.add(row)
        self._session.commit()
        return self._subscription(row.id)

    def list_subscriptions(self, user_id: int) -> list[SubscriptionRecord]:
        ids = self._session.scalars(
            select(SubscriptionRow.id)
            .where(SubscriptionRow.user_id == user_id)
            .order_by(SubscriptionRow.id)
        ).all()
        return [self._subscription(subscription_id) for subscription_id in ids]

    def delete_subscription(self, user_id: int, subscription_id: int) -> bool:
        result = cast(
            "CursorResult[Any]",
            self._session.execute(
                delete(SubscriptionRow).where(
                    SubscriptionRow.id == subscription_id, SubscriptionRow.user_id == user_id
                )
            ),
        )
        self._session.commit()
        return int(result.rowcount) > 0

    def list_notifications(self, user_id: int, limit: int, offset: int) -> list[NotificationRecord]:
        query = (
            observation_select()
            .add_columns(NotificationRow.id, NotificationRow.created_at)
            .join(NotificationRow, NotificationRow.observation_id == ObservationRow.id)
            .where(NotificationRow.user_id == user_id)
            .order_by(desc(NotificationRow.id))
            .limit(limit)
            .offset(offset)
        )
        return [
            NotificationRecord(
                id=row[-2], created_at=row[-1], observation=observation_record(tuple(row[:-2]))
            )
            for row in self._session.execute(query)
        ]

    def count_notifications(self, user_id: int) -> int:
        query = (
            select(func.count())
            .select_from(NotificationRow)
            .where(NotificationRow.user_id == user_id)
        )
        return int(self._session.scalar(query) or 0)

    def notify_opened(self, opened: Sequence[Observation]) -> int:
        """Створює сповіщення підписникам АЗС для щойно відкритих спостережень."""
        created = 0
        for observation in opened:
            observation_id = self._session.scalar(
                select(ObservationRow.id)
                .join(StationRow, StationRow.id == ObservationRow.station_id)
                .join(FuelTypeRow, FuelTypeRow.id == ObservationRow.fuel_type_id)
                .where(
                    StationRow.code == observation.station_code,
                    FuelTypeRow.code == observation.fuel_code,
                    ObservationRow.opened_at == observation.opened_at,
                )
            )
            if observation_id is None:
                continue
            subscribers = self._session.scalars(
                select(SubscriptionRow.user_id)
                .join(StationRow, StationRow.id == SubscriptionRow.station_id)
                .where(StationRow.code == observation.station_code)
            ).all()
            for user_id in subscribers:
                statement = (
                    sqlite_insert(NotificationRow)
                    .values(user_id=user_id, observation_id=observation_id)
                    .on_conflict_do_nothing(index_elements=["user_id", "observation_id"])
                )
                result = cast("CursorResult[Any]", self._session.execute(statement))
                created += int(result.rowcount)
        return created

    def create_fuel_type(self, code: str, name: str, threshold_kop: int) -> FuelTypeRecord | None:
        if self._session.scalar(select(FuelTypeRow.id).where(FuelTypeRow.code == code)) is not None:
            return None
        row = FuelTypeRow(code=code, name=name, threshold_kop=threshold_kop)
        self._session.add(row)
        self._session.commit()
        return _fuel_record(row)

    def update_fuel_type(
        self, code: str, name: str | None, threshold_kop: int | None
    ) -> FuelTypeRecord | None:
        row = self._session.scalars(select(FuelTypeRow).where(FuelTypeRow.code == code)).first()
        if row is None:
            return None
        if name is not None:
            row.name = name
        if threshold_kop is not None:
            row.threshold_kop = threshold_kop
        self._session.commit()
        return _fuel_record(row)

    def _subscription(self, subscription_id: int) -> SubscriptionRecord:
        row = self._session.execute(
            select(
                SubscriptionRow.id,
                SubscriptionRow.created_at,
                StationRow.id,
                StationRow.code,
                StationRow.brand,
                StationRow.address,
                RegionRow.name,
            )
            .select_from(SubscriptionRow)
            .join(StationRow, StationRow.id == SubscriptionRow.station_id)
            .join(RegionRow, RegionRow.id == StationRow.region_id)
            .where(SubscriptionRow.id == subscription_id)
        ).one()
        sub_id, created_at, station_id, code, brand, address, region = row
        return SubscriptionRecord(
            sub_id, StationRecord(station_id, code, brand, address, region), created_at
        )
