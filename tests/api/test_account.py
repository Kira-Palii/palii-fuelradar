import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from tests.api.conftest import auth, ingest, row

pytestmark = pytest.mark.usefixtures("seeded", "tokens")


def test_me_returns_name_and_role(client: TestClient) -> None:
    body = client.get("/api/v1/me", headers=auth("user-token-1")).json()

    assert (body["name"], body["role"]) == ("kira", "user")


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic dXNlcjpwYXNz"}],
    ids=["no token", "wrong token", "wrong scheme"],
)
def test_protected_endpoints_need_a_valid_token(
    client: TestClient, headers: dict[str, str]
) -> None:
    for path in ("/api/v1/me", "/api/v1/observations", "/api/v1/subscriptions"):
        response = client.get(path, headers=headers)

        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"


def test_observation_journal_has_states_and_duration(client: TestClient) -> None:
    body = client.get("/api/v1/observations", headers=auth("user-token-1")).json()

    assert body["total"] == 2
    newest, older = body["items"]  # найновіші першими
    assert (newest["status"], newest["closed_at"], newest["duration_s"]) == ("open", None, None)
    assert newest["max_price_uah"] == 59.5
    assert (older["status"], older["max_price_uah"]) == ("closed", 61.0)
    assert older["duration_s"] == 3 * 24 * 3600
    assert older["station"]["code"] == "S1"
    assert older["fuel_type"] == "A95"


def test_journal_filters(client: TestClient) -> None:
    headers = auth("user-token-1")

    closed = client.get("/api/v1/observations", params={"status": "closed"}, headers=headers)
    open_ = client.get("/api/v1/observations", params={"status": "open"}, headers=headers)
    other_station = client.get("/api/v1/observations", params={"station_id": 2}, headers=headers)
    other_fuel = client.get("/api/v1/observations", params={"fuel_type": "DP"}, headers=headers)

    assert closed.json()["total"] == 1
    assert open_.json()["total"] == 1
    assert other_station.json()["total"] == 0
    assert other_fuel.json()["items"] == []


@pytest.mark.parametrize("params", [{"status": "cooling"}, {"station_id": 0}, {"page_size": 500}])
def test_journal_parameters_are_validated(client: TestClient, params: dict[str, object]) -> None:
    response = client.get("/api/v1/observations", params=params, headers=auth("user-token-1"))

    assert response.status_code == 422


def test_subscribe_returns_201_and_the_station(client: TestClient) -> None:
    response = client.post(
        "/api/v1/subscriptions", json={"station_id": 2}, headers=auth("user-token-1")
    )

    assert response.status_code == 201
    assert response.json()["station"]["code"] == "S2"


def test_duplicate_subscription_is_409(client: TestClient) -> None:
    headers = auth("user-token-1")
    client.post("/api/v1/subscriptions", json={"station_id": 2}, headers=headers)

    response = client.post("/api/v1/subscriptions", json={"station_id": 2}, headers=headers)

    assert response.status_code == 409
    assert "Traceback" not in response.text


def test_subscription_to_a_missing_station_is_404(client: TestClient) -> None:
    response = client.post(
        "/api/v1/subscriptions", json={"station_id": 999}, headers=auth("user-token-1")
    )

    assert response.status_code == 404


@pytest.mark.parametrize("body", [{}, {"station_id": 0}, {"station_id": "abc"}])
def test_bad_subscription_body_is_422(client: TestClient, body: dict[str, object]) -> None:
    response = client.post("/api/v1/subscriptions", json=body, headers=auth("user-token-1"))

    assert response.status_code == 422
    assert response.json()["errors"][0]["loc"][0] == "body"


def test_subscription_requires_a_token(client: TestClient) -> None:
    assert client.post("/api/v1/subscriptions", json={"station_id": 2}).status_code == 401


def test_subscriptions_are_private_and_can_be_cancelled(client: TestClient) -> None:
    mine, theirs = auth("user-token-1"), auth("other-token-2")
    created = client.post("/api/v1/subscriptions", json={"station_id": 2}, headers=mine).json()

    assert len(client.get("/api/v1/subscriptions", headers=mine).json()) == 1
    assert client.get("/api/v1/subscriptions", headers=theirs).json() == []
    path = f"/api/v1/subscriptions/{created['id']}"
    assert client.delete(path, headers=theirs).status_code == 404  # чужу не скасувати
    assert client.delete(path, headers=mine).status_code == 204
    assert client.get("/api/v1/subscriptions", headers=mine).json() == []
    assert client.delete(path, headers=mine).status_code == 404


def test_notification_appears_when_an_observation_opens(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    mine, theirs = auth("user-token-1"), auth("other-token-2")
    client.post("/api/v1/subscriptions", json={"station_id": 2}, headers=mine)

    ingest(factory, [row("S2", "A95", "60,00", 2, region="Київська")])

    body = client.get("/api/v1/notifications", headers=mine).json()
    assert body["total"] == 1
    observation = body["items"][0]["observation"]
    assert (observation["station"]["code"], observation["status"]) == ("S2", "open")
    assert observation["max_price_uah"] == 60.0
    assert client.get("/api/v1/notifications", headers=theirs).json()["total"] == 0


def test_no_notification_without_a_subscription_to_that_station(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    mine = auth("user-token-1")
    client.post("/api/v1/subscriptions", json={"station_id": 3}, headers=mine)

    ingest(factory, [row("S2", "A95", "60,00", 2, region="Київська")])

    assert client.get("/api/v1/notifications", headers=mine).json()["total"] == 0


def test_repeated_ingest_does_not_duplicate_notifications(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    mine = auth("user-token-1")
    client.post("/api/v1/subscriptions", json={"station_id": 2}, headers=mine)
    rows = [row("S2", "A95", "60,00", 2, region="Київська")]

    ingest(factory, rows)
    ingest(factory, rows)

    assert client.get("/api/v1/notifications", headers=mine).json()["total"] == 1


def test_updates_of_an_open_observation_do_not_notify_again(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    mine = auth("user-token-1")
    client.post("/api/v1/subscriptions", json={"station_id": 2}, headers=mine)

    ingest(factory, [row("S2", "A95", "60,00", 2, region="Київська")])
    ingest(factory, [row("S2", "A95", "62,00", 3, region="Київська")])

    assert client.get("/api/v1/notifications", headers=mine).json()["total"] == 1
