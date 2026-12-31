import argparse
import logging
import os
from pathlib import Path

import pytest
from sqlalchemy import text

from fuelradar import cli
from fuelradar.cli import build_parser, collect, main
from fuelradar.config import load_settings
from fuelradar.security import hash_token
from fuelradar.storage.db import make_engine

HEADER = "station_code;brand;address;region;fuel;price;unit;ts\n"
GOOD = "S1;OKKO;вул. Тестова 1;Одеська;А-95;54,99;грн;2026-11-20T10:00:00\n"
IN_KOP = "S2;WOG;вул. Зелена 2;Київська;ДП;5600;коп;2026-11-20T10:05:00\n"
BAD = ";WOG;вул. Зелена 2;Київська;ДП;56,00;грн;2026-11-20T10:05:00\n"


def make_csv(tmp_path: Path) -> Path:
    path = tmp_path / "prices.csv"
    path.write_text(HEADER + GOOD + IN_KOP + BAD, encoding="utf-8")
    return path


@pytest.mark.usefixtures("clean_env")
def test_main_prints_banner(capsys: pytest.CaptureFixture[str]) -> None:
    main([])

    assert "FuelRadar" in capsys.readouterr().out


@pytest.mark.usefixtures("clean_env")
def test_token_is_masked_in_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("API_TOKEN", "super-secret-token-4417")
    caplog.set_level(logging.INFO)

    main([])

    assert "super-secret" not in caplog.text
    assert "4417" in caplog.text


@pytest.mark.usefixtures("clean_env")
def test_invalid_config_gives_exit_code_1(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "LOUD")

    with pytest.raises(SystemExit) as info:
        main([])

    assert info.value.code == 1


@pytest.mark.usefixtures("clean_env")
def test_unknown_log_level_argument_is_rejected() -> None:
    with pytest.raises(SystemExit) as info:
        main(["--log-level", "LOUD"])

    assert info.value.code == 2  # так argparse завершується при неправильному аргументі


@pytest.mark.usefixtures("clean_env")
def test_collect_reads_csv_and_prints_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["collect", str(make_csv(tmp_path)), "--dry-run"])

    out = capsys.readouterr().out
    assert "Прочитано записів: 3" in out
    assert "Відхилено: 1" in out
    assert "Коректних: 2" in out
    assert "з csv: 2" in out
    assert "Одеська: 1" in out


@pytest.mark.usefixtures("clean_env")
def test_collect_without_sources_exits_with_1(caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(SystemExit) as info:
        main(["collect"])

    assert info.value.code == 1
    assert "не вказано жодного джерела" in caplog.text


@pytest.mark.usefixtures("clean_env")
def test_unsupported_file_type_exits_with_1(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "prices.xml"
    path.write_text("<x/>", encoding="utf-8")

    with pytest.raises(SystemExit) as info:
        main(["collect", str(path)])

    assert info.value.code == 1
    assert "unsupported file type: .xml" in caplog.text


@pytest.mark.usefixtures("clean_env")
def test_missing_file_exits_with_1(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(SystemExit) as info:
        main(["collect", str(tmp_path / "no-such.csv")])

    assert info.value.code == 1
    assert "cannot open" in caplog.text


@pytest.mark.usefixtures("clean_env")
def test_unexpected_error_gives_exit_code_2(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(args: argparse.Namespace, settings: object) -> None:
        raise RuntimeError("bug")

    monkeypatch.setattr(cli, "collect", boom)

    with pytest.raises(SystemExit) as info:
        main(["collect"])

    assert info.value.code == 2


@pytest.mark.usefixtures("clean_env")
@pytest.mark.parametrize("value", ["0", "-5", "abc"])
def test_every_must_be_a_positive_integer(value: str) -> None:
    with pytest.raises(SystemExit) as info:
        main(["collect", "--every", value])

    assert info.value.code == 2


@pytest.mark.usefixtures("clean_env")
def test_schedule_repeats_until_interrupted(tmp_path: Path) -> None:
    args = build_parser().parse_args(
        ["collect", str(make_csv(tmp_path)), "--every", "60", "--dry-run"]
    )
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise KeyboardInterrupt

    collect(args, load_settings(), sleep=sleep)

    assert sleeps == [60, 60]


@pytest.mark.usefixtures("clean_env")
def test_schedule_survives_a_failed_run(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    args = build_parser().parse_args(
        ["collect", str(tmp_path / "no-such.csv"), "--every", "5", "--dry-run"]
    )
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        raise KeyboardInterrupt

    collect(args, load_settings(), sleep=sleep)  # не кидає виняток

    assert sleeps == [5]
    assert "запуск не вдався" in caplog.text


@pytest.mark.usefixtures("clean_env")
def test_dry_run_prints_a_note_and_creates_no_database(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db_path = tmp_path / "prices.db"

    main(["collect", str(make_csv(tmp_path)), "--dry-run", "--db", str(db_path)])

    assert "Запис у базу: вимкнено" in capsys.readouterr().out
    assert not db_path.exists()


@pytest.mark.usefixtures("clean_env")
def test_collect_writes_to_the_database_and_second_run_adds_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    csv_path = make_csv(tmp_path)
    db_path = tmp_path / "prices.db"

    main(["collect", str(csv_path), "--db", str(db_path)])
    first = capsys.readouterr().out
    main(["collect", str(csv_path), "--db", str(db_path)])
    second = capsys.readouterr().out

    assert "Записано в базу: 2" in first
    assert "Записано в базу: 0" in second
    assert "Дублікатів: 2" in second
    assert count_rows(db_path, "price_points") == 2
    assert count_rows(db_path, "rejected_records") == 1


@pytest.mark.usefixtures("clean_env")
def test_database_path_comes_from_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "from-env.db"
    monkeypatch.setenv("DB_PATH", str(db_path))

    main(["collect", str(make_csv(tmp_path))])

    assert count_rows(db_path, "price_points") == 2


@pytest.mark.usefixtures("clean_env")
def test_init_db_creates_schema_and_reference_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db_path = tmp_path / "new.db"

    main(["init-db", "--db", str(db_path)])

    out = capsys.readouterr().out
    assert f"База даних: {db_path}" in out
    assert "Ревізія схеми:" in out
    assert "None" not in out
    assert "Видів пального в довіднику: 4" in out
    assert count_rows(db_path, "fuel_types") == 4


SPIKE_ROWS = [
    "S1;OKKO;вул. Тестова 1;Одеська;А-95;59,00;грн;2026-11-10T06:00:00\n",
    "S1;OKKO;вул. Тестова 1;Одеська;А-95;6100;коп;2026-11-11T06:00:00\n",
    "S1;OKKO;вул. Тестова 1;Одеська;А-95;55,00;грн;2026-11-12T06:00:00\n",
    "S1;OKKO;вул. Тестова 1;Одеська;А-95;54,00;грн;2026-11-13T06:00:00\n",
    "S2;WOG;вул. Зелена 2;Київська;ДП;60,00;грн;2026-11-10T06:00:00\n",
]


def make_spike_csv(tmp_path: Path) -> Path:
    path = tmp_path / "spike.csv"
    path.write_text(HEADER + "".join(SPIKE_ROWS), encoding="utf-8")
    return path


@pytest.mark.usefixtures("clean_env")
def test_collect_reports_opened_and_closed_observations(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db_path = tmp_path / "prices.db"

    main(["collect", str(make_spike_csv(tmp_path)), "--db", str(db_path)])

    out = capsys.readouterr().out
    assert "Спостережень відкрито: 2" in out
    assert "Спостережень закрито: 1" in out
    assert count_rows(db_path, "observations") == 2


@pytest.mark.usefixtures("clean_env")
def test_second_collect_opens_no_new_observations(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    csv_path = make_spike_csv(tmp_path)
    db_path = tmp_path / "prices.db"
    main(["collect", str(csv_path), "--db", str(db_path)])
    capsys.readouterr()

    main(["collect", str(csv_path), "--db", str(db_path)])

    out = capsys.readouterr().out
    assert "Спостережень відкрито: 0" in out
    assert "Спостережень закрито: 0" in out
    assert count_rows(db_path, "observations") == 2


@pytest.mark.usefixtures("clean_env")
def test_dry_run_has_no_observation_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["collect", str(make_spike_csv(tmp_path)), "--dry-run"])

    assert "Спостережень" not in capsys.readouterr().out


@pytest.mark.usefixtures("clean_env")
def test_rebuild_observations_restores_them_from_price_history(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db_path = tmp_path / "prices.db"
    main(["collect", str(make_spike_csv(tmp_path)), "--db", str(db_path)])
    engine = make_engine(db_path)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM observations"))
    engine.dispose()
    capsys.readouterr()

    main(["rebuild-observations", "--db", str(db_path)])

    out = capsys.readouterr().out
    assert "Спостережень створено: 2" in out
    assert "З них закрито: 1" in out
    assert "Відкритих зараз: 1" in out
    assert count_rows(db_path, "observations") == 2


@pytest.mark.usefixtures("clean_env")
def test_create_user_prints_the_token_once_and_stores_only_its_hash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db_path = tmp_path / "users.db"

    main(["create-user", "kira", "--db", str(db_path)])

    out = capsys.readouterr().out
    token = out.rsplit(" ", 1)[1].strip()
    assert "Користувача створено: kira" in out
    assert "роль user" in out
    engine = make_engine(db_path)
    with engine.connect() as connection:
        stored = connection.scalar(text("SELECT token FROM users"))
    engine.dispose()
    assert stored == hash_token(token)
    assert stored != token


@pytest.mark.usefixtures("clean_env")
def test_create_user_can_make_an_admin(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["create-user", "boss", "--admin", "--db", str(tmp_path / "users.db")])

    assert "роль admin" in capsys.readouterr().out


@pytest.mark.usefixtures("clean_env")
def test_serve_starts_uvicorn_with_the_chosen_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: calls.append((app, kwargs)))
    monkeypatch.delenv("DB_PATH", raising=False)

    main(["serve", "--port", "9000", "--db", str(tmp_path / "x.db")])

    assert calls[0][0] == "fuelradar.api.app:app"
    assert calls[0][1]["port"] == 9000
    assert calls[0][1]["host"] == "127.0.0.1"
    assert os.environ["DB_PATH"] == str(tmp_path / "x.db")
    monkeypatch.delenv("DB_PATH")


def count_rows(db_path: Path, table: str) -> int:
    engine = make_engine(db_path)
    try:
        with engine.connect() as connection:
            return int(connection.scalar(text(f"SELECT COUNT(*) FROM {table}")) or 0)
    finally:
        engine.dispose()
