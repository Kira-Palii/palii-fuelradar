"""Вимірювання для звіту: пам'ять ледачої й жадібної обробки, асинхронний збір, ключова операція.

    python scripts/measure_pipeline.py

Дані й бази створюються в тимчасовому каталозі; справжня база не змінюється.
"""

import statistics
import tempfile
import threading
import time
import tracemalloc
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from fake_api import ApiServer, build_rows, write_csv

from fuelradar.api.deps import PriceRecorder
from fuelradar.domain.models import PricePoint
from fuelradar.services.observations import ObservationReport
from fuelradar.services.pipeline import Pipeline
from fuelradar.services.ports import Source
from fuelradar.services.sinks import DryRunSink
from fuelradar.sources.api import ApiSource
from fuelradar.sources.async_api import AsyncApiSource
from fuelradar.sources.csv_file import CsvSource
from fuelradar.sources.http_client import make_async_client, make_client
from fuelradar.storage.db import make_engine, make_session_factory
from fuelradar.storage.migrate import prepare_database
from fuelradar.wiring import make_price_sink

START = date(2026, 11, 1)


class GreedySource:
    """Антиприклад: спершу зчитує весь файл у список."""

    name = "greedy"

    def __init__(self, inner: Source) -> None:
        self._inner = inner

    def read(self) -> Iterator[dict[str, Any]]:
        yield from list(self._inner.read())


def peak_mib(source: Source) -> float:
    tracemalloc.start()
    Pipeline([source], DryRunSink()).run()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return peak / 1024 / 1024


def seconds(action: Callable[[], object], repeat: int = 3) -> float:
    times = []
    for _ in range(repeat):
        started = time.perf_counter()
        action()
        times.append(time.perf_counter() - started)
    return statistics.median(times)


def memory(folder: Path) -> None:
    print("Дослід 1. Пікова пам'ять конвеєра, МіБ")
    for stations in (10, 40, 120):
        path = folder / f"{stations}.csv"
        rows = build_rows(7, START, 30, stations)
        write_csv(rows, path)
        count = len(rows)
        del rows
        lazy, greedy = peak_mib(CsvSource(path)), peak_mib(GreedySource(CsvSource(path)))
        print(f"  {count:>7} записів: ледаче {lazy:6.2f}, жадібне {greedy:7.2f}")


def network() -> None:
    print("Дослід 2. Збір 2411 записів сторінками по 50, затримка відповіді 50 мс")
    rows = build_rows(7, START, 30, 3)[:2411]
    server = ApiServer(("127.0.0.1", 0), rows, 0.05, "")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    with make_client(url) as client:
        base = seconds(lambda: list(ApiSource(client, page_size=50).read()))
    print(f"  послідовно: {base:5.2f} с")
    for limit in (2, 5, 10, 20):
        source = AsyncApiSource(partial(make_async_client, url), page_size=50, concurrency=limit)
        spent = seconds(lambda s=source: list(s.read()))  # type: ignore[misc]
        print(f"  одночасно {limit:>2}: {spent:5.2f} с (у {base / spent:.1f} раза швидше)")
    server.shutdown()


def writing(folder: Path) -> None:
    path = folder / "40.csv"
    times, saved = [], 0
    for n in range(3):
        db = folder / f"{n}.db"
        prepare_database(db)
        engine = make_engine(db)
        sink = make_price_sink(make_session_factory(engine), ObservationReport())
        started = time.perf_counter()
        saved = Pipeline([CsvSource(path)], sink).run().saved
        times.append(time.perf_counter() - started)
        engine.dispose()
    spent = statistics.median(times)
    print(f"Дослід 3. Повний збір у базу: {saved} цін за {spent:.2f} с, {saved / spent:,.0f} за с")


def key_operation(folder: Path) -> None:
    db = folder / "0.db"
    engine = make_engine(db)
    recorder = PriceRecorder(make_session_factory(engine))
    first = datetime(2027, 1, 1)
    times = []
    for n in range(200):
        price = 7500 if n % 4 < 2 else 5500  # спостереження по черзі відкривається й закривається
        moment = first + timedelta(minutes=n)
        point = PricePoint("UA-01-001", "", "", "Одеська", "A95", price, moment)
        started = time.perf_counter()
        recorder.record(point)
        times.append((time.perf_counter() - started) * 1000)
    engine.dispose()
    times.sort()
    print(
        f"Дослід 4. Ключова операція (200 разів): медіана {times[100]:.1f} мс, p95 {times[190]:.1f} мс"
    )


def main() -> None:
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        memory(folder)
        network()
        writing(folder)
        key_operation(folder)


if __name__ == "__main__":
    main()
