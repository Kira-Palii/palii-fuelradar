import pytest
from fastapi.testclient import TestClient

from tests.api.conftest import auth

pytestmark = pytest.mark.usefixtures("seeded", "tokens")
ADMIN = auth("admin-token-3")
NEW = {"code": "UA-09-001", "brand": "WOG", "address": "вул. Нова, 1", "region": "Сумська"}


def test_station_full_cycle(client: TestClient) -> None:
    created = client.post("/api/v1/stations", json=NEW, headers=ADMIN)
    path = f"/api/v1/stations/{created.json()['id']}"
    changed = client.put(path, json=NEW | {"brand": "OKKO", "region": "Одеська"}, headers=ADMIN)

    assert created.status_code == 201
    assert (changed.status_code, changed.json()["brand"]) == (200, "OKKO")
    assert client.get(path).json() == changed.json()
    assert client.delete(path, headers=ADMIN).status_code == 204
    assert client.get(path).status_code == 404
    assert client.delete(path, headers=ADMIN).status_code == 404
    assert client.put(path, json=NEW, headers=ADMIN).status_code == 404


def test_station_code_is_unique(client: TestClient) -> None:
    client.post("/api/v1/stations", json=NEW, headers=ADMIN)

    assert client.post("/api/v1/stations", json=NEW, headers=ADMIN).status_code == 409


def test_station_with_history_is_not_deleted(client: TestClient) -> None:
    assert client.delete("/api/v1/stations/1", headers=ADMIN).status_code == 409
    assert client.get("/api/v1/stations/1").status_code == 200


def test_fuel_type_full_cycle(client: TestClient) -> None:
    body = {"code": "E10", "name": "E10", "threshold_uah": 50}

    assert client.post("/api/v1/fuel-types", json=body, headers=ADMIN).status_code == 201
    assert client.get("/api/v1/fuel-types/E10").json()["threshold_uah"] == 50
    assert client.delete("/api/v1/fuel-types/E10", headers=ADMIN).status_code == 204
    assert client.get("/api/v1/fuel-types/E10").status_code == 404
    assert client.delete("/api/v1/fuel-types/E10", headers=ADMIN).status_code == 404
    assert client.delete("/api/v1/fuel-types/A95", headers=ADMIN).status_code == 409


@pytest.mark.parametrize("headers", [{}, auth("user-token-1")])
def test_only_admin_changes_catalog(client: TestClient, headers: dict[str, str]) -> None:
    expected = 403 if headers else 401

    assert client.post("/api/v1/stations", json=NEW, headers=headers).status_code == expected
    assert client.delete("/api/v1/fuel-types/A95", headers=headers).status_code == expected
