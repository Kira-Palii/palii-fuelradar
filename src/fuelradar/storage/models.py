"""Таблиці бази даних. Це не доменні моделі: вони описують, як зберігати, а не що це таке."""

from datetime import UTC, datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Імена обмежень задаються один раз: Alembic потребує їх, щоб змінювати таблиці SQLite.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    """SQLite не зберігає часових поясів, тому всюди UTC без зсуву."""
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    """Спільний предок усіх таблиць: тримає метадані схеми."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class RegionRow(Base):
    __tablename__ = "regions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)


class StationRow(Base):
    __tablename__ = "stations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    brand: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    address: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"), nullable=False)


class FuelTypeRow(Base):
    __tablename__ = "fuel_types"
    __table_args__ = (CheckConstraint("threshold_kop > 0", name="threshold_positive"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(16), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    threshold_kop: Mapped[int] = mapped_column(Integer, nullable=False)


class PriceRow(Base):
    """Вимірювання ціни: сполучна таблиця зв'язку «багато-до-багатьох» АЗС ↔ пальне."""

    __tablename__ = "price_points"
    __table_args__ = (
        UniqueConstraint(
            "station_id", "fuel_type_id", "collected_at", name="uq_price_points_station_fuel_time"
        ),
        CheckConstraint("price_kop > 0", name="price_positive"),
        # Під запити аналітики: «ціни цього пального за період».
        Index("ix_price_points_fuel_collected", "fuel_type_id", "collected_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), nullable=False)
    fuel_type_id: Mapped[int] = mapped_column(ForeignKey("fuel_types.id"), nullable=False)
    price_kop: Mapped[int] = mapped_column(Integer, nullable=False)
    collected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class ObservationRow(Base):
    """Спостереження цінової аномалії. Логіка відкриття й закриття з'явиться на етапі 4."""

    __tablename__ = "observations"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'closed')", name="status_valid"),
        # Для пари «АЗС + пальне» може існувати лише одне відкрите спостереження.
        Index(
            "uq_observations_one_open",
            "station_id",
            "fuel_type_id",
            unique=True,
            sqlite_where=text("status = 'open'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), nullable=False)
    fuel_type_id: Mapped[int] = mapped_column(ForeignKey("fuel_types.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    opened_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    max_price_kop: Mapped[int] = mapped_column(Integer, nullable=False)
    normal_streak: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_s: Mapped[int | None] = mapped_column(Integer, nullable=True)


class RejectedRow(Base):
    """Відхилений запис: сирий вигляд і причина. fingerprint робить запис ідемпотентним."""

    __tablename__ = "rejected_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    raw: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class UserRow(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('user', 'admin')", name="role_valid"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    token: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    role: Mapped[str] = mapped_column(String(10), nullable=False, default="user")


class SubscriptionRow(Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        UniqueConstraint("user_id", "station_id", name="uq_subscriptions_user_station"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class NotificationRow(Base):
    """Сповіщення підписникові АЗС про відкриття спостереження."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "observation_id", name="uq_notifications_user_observation"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("observations.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
