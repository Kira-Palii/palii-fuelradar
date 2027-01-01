"""Сценарій допуску: реєстрація → підписка → ключова операція → сповіщення, усе через API."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fuelradar.api.app import create_app
from fuelradar.api.deps import get_engine, get_settings
from fuelradar.cli import main
from tests.api.conftest import auth

ADMIN = "admin-token-for-tests"


@pytest.fixture
def deployed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clean_env: None
) -> Iterator[TestClient]:
    """Як на хостингу: команда seed, токен адміністратора в середовищі, потім старт API."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "deployed.db"))
    monkeypatch.setenv("ADMIN_TOKEN", ADMIN)
    main(["seed"])
    get_settings.cache_clear()
    get_engine.cache_clear()
    with TestClient(create_app()) as client:
        yield client
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()


def register(client: TestClient, name: str = "kira") -> dict[str, str]:
    response = client.post("/api/v1/users", json={"name": name})
    assert response.status_code == 201
    return auth(response.json()["token"])


def test_registration_gives_a_working_user_token(deployed: TestClient) -> None:
    headers = register(deployed)

    me = deployed.get("/api/v1/me", headers=headers).json()

    assert (me["name"], me["role"]) == ("kira", "user")


def test_role_cannot_be_chosen_at_registration(deployed: TestClient) -> None:
    body = deployed.post("/api/v1/users", json={"name": "eve", "role": "admin"}).json()

    assert body["role"] == "user"


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_bad_name_is_rejected(deployed: TestClient, name: str) -> None:
    assert deployed.post("/api/v1/users", json={"name": name}).status_code == 422


def test_whole_scenario_works_through_the_api(deployed: TestClient) -> None:
    user = register(deployed)
    deployed.post("/api/v1/subscriptions", json={"station_id": 1}, headers=user)
    price = {
        "station_id": 1,
        "fuel_type": "A95",
        "price_uah": 75,
        "collected_at": "2027-01-02T10:00:00Z",
    }

    first = deployed.post("/api/v1/prices", json=price, headers=auth(ADMIN))
    repeated = deployed.post("/api/v1/prices", json=price, headers=auth(ADMIN))

    assert (first.status_code, first.json()["observations_opened"]) == (201, 1)
    assert (repeated.status_code, repeated.json()["created"]) == (200, False)
    notifications = deployed.get("/api/v1/notifications", headers=user).json()
    assert notifications["total"] == 1
    assert notifications["items"][0]["observation"]["max_price_uah"] == 75.0


def test_only_admin_adds_prices(deployed: TestClient) -> None:
    price = {"station_id": 1, "fuel_type": "A95", "price_uah": 75}

    assert deployed.post("/api/v1/prices", json=price).status_code == 401
    assert (
        deployed.post("/api/v1/prices", json=price, headers=register(deployed)).status_code == 403
    )


@pytest.mark.parametrize(
    ("change", "code"),
    [({"station_id": 9999}, 404), ({"fuel_type": "E10"}, 404), ({"price_uah": 5}, 422)],
)
def test_bad_price_is_rejected(deployed: TestClient, change: dict[str, object], code: int) -> None:
    price = {"station_id": 1, "fuel_type": "A95", "price_uah": 75} | change

    assert deployed.post("/api/v1/prices", json=price, headers=auth(ADMIN)).status_code == code


def test_seed_fills_the_database_once(
    deployed: TestClient, capsys: pytest.CaptureFixture[str]
) -> None:
    before = deployed.get("/healthz").json()
    main(["seed"])

    assert before["prices"] > 1000
    assert deployed.get("/healthz").json() == before
    assert "Записано в базу: 0" in capsys.readouterr().out


def test_short_admin_token_is_a_config_error(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ADMIN_TOKEN", "short")

    with pytest.raises(SystemExit) as info:
        main([])

    assert info.value.code == 1
