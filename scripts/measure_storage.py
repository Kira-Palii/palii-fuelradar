"""Вимірювання для звіту: вплив індексу на запит і вплив межі транзакції на запис.

    python scripts/measure_storage.py --db data/fuelradar.db

Обидва досліди працюють на КОПІЇ бази: схема справжньої бази змінюється лише міграціями.
"""

import argparse
import shutil
import sqlite3
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Scenario:
    title: str
    sql: str
    index_name: str
    create_index: str


SCENARIOS = [
    Scenario(
        title="ціна пального за 3 доби (багато різних значень часу)",
        sql=(
            "SELECT AVG(price_kop) FROM price_points WHERE fuel_type_id = 1 "
            "AND collected_at >= :start AND collected_at < datetime(:start, '+3 days')"
        ),
        index_name="ix_price_points_fuel_collected",
        create_index=(
            "CREATE INDEX ix_price_points_fuel_collected ON price_points (fuel_type_id, collected_at)"
        ),
    ),
    Scenario(
        title="АЗС однієї області (лише 8 різних значень, мала таблиця)",
        sql="SELECT COUNT(*) FROM stations WHERE region_id = 3",
        index_name="ix_stations_region_id",
        create_index="CREATE INDEX ix_stations_region_id ON stations (region_id)",
    ),
]


def plan(connection: sqlite3.Connection, sql: str, params: dict[str, str]) -> str:
    rows = connection.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
    return "; ".join(str(row[3]) for row in rows)


def milliseconds(connection: sqlite3.Connection, sql: str, params: dict[str, str], n: int) -> float:
    started = time.perf_counter()
    for _ in range(n):
        connection.execute(sql, params).fetchall()
    return (time.perf_counter() - started) * 1000 / n


def experiment_index(db_path: Path, repeat: int) -> None:
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy.db"
        shutil.copy(db_path, copy)
        connection = sqlite3.connect(copy)
        rows = connection.execute("SELECT COUNT(*) FROM price_points").fetchone()[0]
        start = connection.execute("SELECT MIN(collected_at) FROM price_points").fetchone()[0]
        params = {"start": str(start)[:10]}
        print(f"Дослід 1. Вплив індексу (рядків у price_points: {rows})\n")
        for scenario in SCENARIOS:
            connection.execute(f"DROP INDEX IF EXISTS {scenario.index_name}")
            query_params = params if ":start" in scenario.sql else {}
            before = milliseconds(connection, scenario.sql, query_params, repeat)
            plan_before = plan(connection, scenario.sql, query_params)
            connection.execute(scenario.create_index)
            after = milliseconds(connection, scenario.sql, query_params, repeat)
            plan_after = plan(connection, scenario.sql, query_params)
            print(scenario.title)
            print(f"  без індексу: {before:8.3f} мс  {plan_before}")
            print(f"  з індексом:  {after:8.3f} мс  {plan_after}\n")
        connection.close()


def experiment_transactions(rows: int) -> None:
    print(f"Дослід 2. Межа транзакції ({rows} рядків)\n")
    data = [(f"S{n}", n) for n in range(rows)]
    variants = ("коміт після кожного рядка", "одна транзакція", "executemany, одна транзакція")
    for variant in variants:
        with tempfile.TemporaryDirectory() as folder:
            connection = sqlite3.connect(Path(folder) / "t.db")
            connection.execute("CREATE TABLE t (code TEXT, value INTEGER)")
            started = time.perf_counter()
            if variant == variants[0]:
                for row in data:
                    connection.execute("INSERT INTO t VALUES (?, ?)", row)
                    connection.commit()
            elif variant == variants[1]:
                for row in data:
                    connection.execute("INSERT INTO t VALUES (?, ?)", row)
                connection.commit()
            else:
                connection.executemany("INSERT INTO t VALUES (?, ?)", data)
                connection.commit()
            elapsed = time.perf_counter() - started
            connection.close()
        print(f"  {variant:32} {elapsed:8.2f} с  {rows / elapsed:12,.0f} рядків/с")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/fuelradar.db"))
    parser.add_argument("--rows", type=int, default=20_000, help="рядків у досліді 2")
    parser.add_argument("--repeat", type=int, default=50, help="повторів кожного запиту")
    args = parser.parse_args()
    experiment_index(args.db, args.repeat)
    experiment_transactions(args.rows)


if __name__ == "__main__":
    main()
