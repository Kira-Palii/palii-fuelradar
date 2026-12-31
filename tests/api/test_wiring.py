"""Справжнє складання без підмін: окрема база, окремі сесії на кожен запит, міграції зі старту."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fuelradar.api.app import create_app
from fuelradar.api.deps import get_engine, get_settings
from fuelradar.cli import main

HEADER = "station_code;brand;address;region;fuel;price;unit;ts\n"


def prices_csv(tmp_path: Path, name: str, *rows: str) -> Path:
    path = tmp_path / name
    path.write_text(HEADER + "".join(rows), encoding="utf-8")
    return path


def csv_row(price: str, day: int) -> str:
    return f"S1;OKKO;вул. Тестова 1;Одеська;А-95;{price};грн;2026-11-{10 + day}T06:00:00\n"


@pytest.fixture
def real_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clean_env: None
) -> Iterator[TestClient]:
    monkeypatch.setenv("DB_PATH", str(tmp_path / "real.db"))
    get_settings.cache_clear()
    get_engine.cache_clear()
    with TestClient(create_app()) as client:  # with: виконується життєвий цикл (міграції)
        yield client
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()


def token_from(output: str) -> str:
    line = next(line for line in output.splitlines() if line.startswith("Токен"))
    return line.rsplit(" ", 1)[1]


def test_startup_creates_the_database_and_reference_data(real_client: TestClient) -> None:
    assert real_client.get("/health").json() == {"status": "ok", "prices": 0}
    assert len(real_client.get("/api/v1/fuel-types").json()) == 4


def test_data_collected_by_the_cli_is_visible_through_the_api(
    real_client: TestClient, tmp_path: Path
) -> None:
    main(["collect", str(prices_csv(tmp_path, "a.csv", csv_row("55,00", 0), csv_row("56,00", 1)))])

    assert real_client.get("/health").json()["prices"] == 2
    assert real_client.get("/api/v1/stations").json()["total"] == 1


def test_token_from_the_cli_opens_the_protected_endpoints(
    real_client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["create-user", "kira"])
    token = token_from(capsys.readouterr().out)

    response = real_client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})

    assert response.json()["name"] == "kira"
    assert real_client.get("/api/v1/me").status_code == 401


def test_subscription_survives_between_requests(
    real_client: TestClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Різні запити — різні сесії, але та сама база: запис справді зафіксовано."""
    main(["collect", str(prices_csv(tmp_path, "a.csv", csv_row("55,00", 0)))])
    main(["create-user", "kira"])
    headers = {"Authorization": f"Bearer {token_from(capsys.readouterr().out)}"}

    created = real_client.post("/api/v1/subscriptions", json={"station_id": 1}, headers=headers)
    duplicate = real_client.post("/api/v1/subscriptions", json={"station_id": 1}, headers=headers)

    assert (created.status_code, duplicate.status_code) == (201, 409)
    assert len(real_client.get("/api/v1/subscriptions", headers=headers).json()) == 1


def test_whole_scenario_from_subscription_to_notification(
    real_client: TestClient, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["collect", str(prices_csv(tmp_path, "a.csv", csv_row("55,00", 0)))])
    main(["create-user", "kira"])
    headers = {"Authorization": f"Bearer {token_from(capsys.readouterr().out)}"}
    real_client.post("/api/v1/subscriptions", json={"station_id": 1}, headers=headers)

    main(["collect", str(prices_csv(tmp_path, "b.csv", csv_row("59,00", 1), csv_row("61,00", 2)))])

    journal = real_client.get("/api/v1/observations", headers=headers).json()
    notifications = real_client.get("/api/v1/notifications", headers=headers).json()
    assert journal["total"] == 1
    assert journal["items"][0]["max_price_uah"] == 61.0
    assert notifications["total"] == 1


def test_admin_change_is_persisted(
    real_client: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["create-user", "boss", "--admin"])
    headers = {"Authorization": f"Bearer {token_from(capsys.readouterr().out)}"}

    real_client.put("/api/v1/fuel-types/A95", json={"threshold_uah": 61.5}, headers=headers)

    listed = {f["code"]: f["threshold_uah"] for f in real_client.get("/api/v1/fuel-types").json()}
    assert listed["A95"] == 61.5
