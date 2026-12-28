from collections.abc import Sequence
from typing import Any

import pytest

from fuelradar.domain.models import PricePoint
from fuelradar.errors import SourceError
from fuelradar.services.pipeline import Pipeline
from fuelradar.services.sinks import DryRunSink
from tests.helpers import FakeSource, RecordingSink, raw_row


def rows(count: int, **changes: Any) -> list[dict[str, Any]]:
    """Коректні записи з різними АЗС, щоб їх було легко відрізнити."""
    return [raw_row(station_code=f"S{n}", **changes) for n in range(count)]


def test_valid_rows_reach_the_sink_in_batches() -> None:
    sink = RecordingSink()

    stats = Pipeline([FakeSource(rows(5))], sink, batch_size=2).run()

    assert [len(batch) for batch in sink.batches] == [2, 2, 1]
    assert stats.read == 5
    assert stats.valid == 5
    assert stats.saved == 5


def test_invalid_rows_are_rejected_with_reason_not_raised() -> None:
    sink = RecordingSink()
    source = FakeSource([raw_row(), raw_row(fuel="B-100"), raw_row(price="abc")], name="test")

    stats = Pipeline([source], sink).run()

    assert (stats.read, stats.valid, stats.rejected) == (3, 1, 2)
    assert [name for name, _ in sink.rejected] == ["test", "test"]
    assert "unknown fuel" in sink.rejected[0][1]
    assert "price" in sink.rejected[1][1]


def test_rejected_rows_never_reach_save_batch() -> None:
    sink = RecordingSink()

    Pipeline([FakeSource([raw_row(station_code=""), raw_row()])], sink).run()

    assert sum(len(batch) for batch in sink.batches) == 1


def test_non_mapping_garbage_is_rejected_too() -> None:
    sink = RecordingSink()
    garbage: dict[str, Any] = {}

    stats = Pipeline([FakeSource([garbage])], sink).run()

    assert stats.rejected == 1
    assert "station_code" in sink.rejected[0][1]


def test_stats_are_split_by_source_and_region() -> None:
    first = FakeSource([raw_row(region="Одеська")], name="a")
    second = FakeSource([raw_row(region="Львівська"), raw_row(region="Львівська")], name="b")

    stats = Pipeline([first, second], RecordingSink()).run()

    assert stats.by_source == {"a": 1, "b": 2}
    assert stats.by_region == {"Одеська": 1, "Львівська": 2}


def test_reading_is_lazy() -> None:
    """Перший пакет віддається приймачеві, коли з джерела прочитано лише його частину."""
    source = FakeSource(rows(10))
    seen_when_saved: list[int] = []

    class Probe(RecordingSink):
        def save_batch(self, points: Sequence[PricePoint]) -> int:
            seen_when_saved.append(source.consumed)
            return super().save_batch(points)

    Pipeline([source], Probe(), batch_size=2).run()

    assert seen_when_saved[0] == 2
    assert source.consumed == 10


def test_empty_source_does_not_call_the_sink() -> None:
    sink = RecordingSink()

    stats = Pipeline([FakeSource([])], sink).run()

    assert sink.batches == []
    assert (stats.read, stats.valid, stats.saved) == (0, 0, 0)


def test_duplicates_are_what_the_sink_did_not_insert() -> None:
    class HalfNew(RecordingSink):
        def save_batch(self, points: Sequence[PricePoint]) -> int:
            super().save_batch(points)
            return len(points) // 2

    stats = Pipeline([FakeSource(rows(4))], HalfNew(), batch_size=4).run()

    assert (stats.valid, stats.saved, stats.duplicates) == (4, 2, 2)


def test_source_error_stops_the_run() -> None:
    class Broken:
        name = "broken"

        def read(self) -> Any:
            raise SourceError("boom")
            yield  # робить функцію генератором

    with pytest.raises(SourceError):
        Pipeline([Broken()], RecordingSink()).run()


@pytest.mark.parametrize("size", [0, -1])
def test_batch_size_must_be_positive(size: int) -> None:
    with pytest.raises(ValueError):
        Pipeline([], RecordingSink(), batch_size=size)


def test_dry_run_sink_counts_everything_as_new() -> None:
    stats = Pipeline([FakeSource(rows(3) + [raw_row(fuel="?")])], DryRunSink()).run()

    assert (stats.valid, stats.saved, stats.rejected) == (3, 3, 1)


def test_sink_is_flushed_once_at_the_end() -> None:
    sink = RecordingSink()

    Pipeline([FakeSource(rows(3)), FakeSource(rows(2))], sink, batch_size=2).run()

    assert sink.flushed == 1


def test_sink_is_flushed_even_when_the_source_fails() -> None:
    class Broken:
        name = "broken"

        def read(self) -> Any:
            raise SourceError("boom")
            yield  # робить функцію генератором

    sink = RecordingSink()

    with pytest.raises(SourceError):
        Pipeline([Broken()], sink).run()

    assert sink.flushed == 1
