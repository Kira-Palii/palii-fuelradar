from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, select

from fuelradar.storage.db import make_engine, make_session_factory
from fuelradar.storage.migrate import alembic_config, current_revision, prepare_database, upgrade
from fuelradar.storage.models import Base, FuelTypeRow
from fuelradar.storage.seed import DEFAULT_FUEL_TYPES

TABLES = {
    "regions",
    "stations",
    "fuel_types",
    "price_points",
    "observations",
    "rejected_records",
    "users",
    "subscriptions",
}


def test_upgrade_creates_all_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "m.db"

    upgrade(db_path)

    engine = make_engine(db_path)
    assert TABLES <= set(inspect(engine).get_table_names())
    assert current_revision(db_path) is not None
    engine.dispose()


def test_migrations_match_the_models(tmp_path: Path) -> None:
    """Те саме, що перевіряє `alembic check`: зміна моделі без міграції — помилка."""
    db_path = tmp_path / "m.db"
    upgrade(db_path)
    engine = make_engine(db_path)

    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"render_as_batch": True})
        differences = compare_metadata(context, Base.metadata)

    engine.dispose()
    assert differences == []


def test_upgrade_twice_is_harmless(tmp_path: Path) -> None:
    db_path = tmp_path / "m.db"

    upgrade(db_path)
    first = current_revision(db_path)
    upgrade(db_path)

    assert current_revision(db_path) == first


def test_downgrade_to_base_removes_the_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "m.db"
    upgrade(db_path)

    command.downgrade(alembic_config(db_path), "base")

    engine = make_engine(db_path)
    assert not TABLES & set(inspect(engine).get_table_names())
    engine.dispose()


def test_prepare_database_seeds_fuel_types_once(tmp_path: Path) -> None:
    db_path = tmp_path / "m.db"

    prepare_database(db_path)
    prepare_database(db_path)

    engine = make_engine(db_path)
    with make_session_factory(engine)() as session:
        codes = session.scalars(select(FuelTypeRow.code).order_by(FuelTypeRow.code)).all()
    engine.dispose()
    assert codes == sorted(code for code, _, _ in DEFAULT_FUEL_TYPES)
