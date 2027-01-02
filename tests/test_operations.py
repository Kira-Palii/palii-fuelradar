"""Експлуатація: звіт, резервна копія, паралельні звернення до ключової операції."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from fuelradar.api.deps import PriceRecorder
from fuelradar.cli import main
from fuelradar.domain.models import PricePoint
from fuelradar.storage.accounts import SqlAccounts
from fuelradar.storage.db import make_engine, make_session_factory
from fuelradar.storage.models import NotificationRow, ObservationRow, PriceRow


@pytest.fixture
def db(tmp_path: Path, clean_env: None) -> Path:
    path = tmp_path / "work.db"
    main(["seed", "--db", str(path)])
    return path


def count_prices(path: Path) -> int:
    engine = make_engine(path)
    with make_session_factory(engine)() as session:
        count = session.scalar(select(func.count()).select_from(PriceRow))
    engine.dispose()
    return count or 0


def test_backup_restores_lost_data(db: Path, tmp_path: Path) -> None:
    before = count_prices(db)
    main(["backup", str(tmp_path / "copy.db"), "--db", str(db)])
    db.unlink()

    main(["restore", str(tmp_path / "copy.db"), "--db", str(db)])

    assert count_prices(db) == before > 1000


def test_broken_backup_does_not_touch_the_database(db: Path, tmp_path: Path) -> None:
    before = count_prices(db)
    bad = tmp_path / "bad.db"
    bad.write_text("це не база", encoding="utf-8")

    for copy in (bad, tmp_path / "absent.db"):
        with pytest.raises(SystemExit) as info:
            main(["restore", str(copy), "--db", str(db)])
        assert info.value.code == 1
    assert count_prices(db) == before


def test_report_prints_regions(db: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["report", "--fuel", "А-95", "--year", "2026", "--db", str(db)])

    out = capsys.readouterr().out
    assert "A95" in out
    assert "Одеська" in out
    assert len(out.strip().splitlines()) >= 10


def test_report_is_written_to_csv(db: Path, tmp_path: Path) -> None:
    target = tmp_path / "report.csv"
    main(["report", "--csv", str(target), "--db", str(db)])

    lines = target.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0].startswith("region;avg_uah")
    assert len(lines) == 9  # заголовок і 8 областей


def test_report_for_unknown_fuel_fails(db: Path) -> None:
    with pytest.raises(SystemExit) as info:
        main(["report", "--fuel", "E85", "--db", str(db)])

    assert info.value.code == 1


def point(price_kop: int, minute: int) -> PricePoint:
    return PricePoint(
        "S1", "OKKO", "a", "Одеська", "A95", price_kop, datetime(2026, 11, 1, 6, minute)
    )


def test_parallel_repeats_create_one_record(factory: sessionmaker[Session]) -> None:
    """20 однакових запитів одночасно: одна ціна, одне спостереження, одне сповіщення."""
    recorder = PriceRecorder(factory)
    recorder.record(point(5500, 0))
    with factory() as session:
        accounts = SqlAccounts(session)
        accounts.add_subscription(accounts.create_user("kira", "h" * 64, "user").id, 1)

    with ThreadPoolExecutor(20) as pool:
        results = list(pool.map(lambda _n: recorder.record(point(7500, 1))[0], range(20)))

    with factory() as session:
        counts = [
            session.scalar(select(func.count()).select_from(table))
            for table in (PriceRow, ObservationRow, NotificationRow)
        ]
    assert sum(results) == 1
    assert counts == [2, 1, 1]


def test_parallel_different_prices_share_one_observation(factory: sessionmaker[Session]) -> None:
    recorder = PriceRecorder(factory)

    with ThreadPoolExecutor(10) as pool:
        list(pool.map(lambda n: recorder.record(point(7000 + n, n)), range(10)))

    with factory() as session:
        rows = session.scalars(select(ObservationRow)).all()
    assert len(rows) == 1
    assert rows[0].max_price_kop == 7009
