from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from fuelradar.services.pipeline import Pipeline
from fuelradar.storage.models import PriceRow, RejectedRow
from fuelradar.storage.sink import SqlPriceSink
from tests.helpers import FakeSource, raw_row


def count(factory: sessionmaker[Session], model: type) -> int:
    with factory() as session:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)


def rows() -> list[dict[str, object]]:
    return [
        raw_row(station_code="S1"),
        raw_row(station_code="S2", fuel="ДП", price="5600", unit="коп"),
        raw_row(station_code="S1"),  # дублікат першого
        raw_row(station_code=""),  # биті записи
        raw_row(fuel="B-100"),
    ]


def test_pipeline_writes_valid_rows_and_rejected_records(factory: sessionmaker[Session]) -> None:
    sink = SqlPriceSink(factory)

    stats = Pipeline([FakeSource(rows())], sink, batch_size=2).run()

    assert (stats.read, stats.valid, stats.rejected) == (5, 3, 2)
    assert (stats.saved, stats.duplicates) == (2, 1)
    assert count(factory, PriceRow) == 2
    assert count(factory, RejectedRow) == 2


def test_second_run_changes_nothing(factory: sessionmaker[Session]) -> None:
    Pipeline([FakeSource(rows())], SqlPriceSink(factory), batch_size=2).run()

    stats = Pipeline([FakeSource(rows())], SqlPriceSink(factory), batch_size=2).run()

    assert stats.saved == 0
    assert stats.duplicates == stats.valid
    assert count(factory, PriceRow) == 2
    assert count(factory, RejectedRow) == 2


def test_rejected_records_are_flushed_at_the_end(factory: sessionmaker[Session]) -> None:
    """Відхилені записи після останньої пачки не губляться."""
    sink = SqlPriceSink(factory)

    Pipeline([FakeSource([raw_row(), raw_row(station_code="")])], sink, batch_size=5).run()

    assert count(factory, RejectedRow) == 1


def test_only_rejected_rows_are_still_stored(factory: sessionmaker[Session]) -> None:
    sink = SqlPriceSink(factory)

    Pipeline([FakeSource([raw_row(fuel="?")])], sink).run()

    assert count(factory, PriceRow) == 0
    assert count(factory, RejectedRow) == 1


def test_stored_prices_are_normalized(factory: sessionmaker[Session]) -> None:
    sink = SqlPriceSink(factory)

    Pipeline(
        [
            FakeSource(
                [raw_row(price="54,99"), raw_row(station_code="S2", price="5499", unit="коп")]
            )
        ],
        sink,
    ).run()

    with factory() as session:
        prices = session.scalars(select(PriceRow.price_kop)).all()
        times = session.scalars(select(PriceRow.collected_at)).all()
    assert prices == [5499, 5499]
    assert times == [datetime(2026, 11, 20, 10, 0)] * 2
