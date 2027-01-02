import json
import logging
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fuelradar.api.app import create_app
from fuelradar.errors import StorageError
from fuelradar.logging_setup import JsonFormatter, request_id_var
from tests.api.conftest import auth

pytestmark = pytest.mark.usefixtures("seeded", "tokens")


@pytest.mark.parametrize(
    ("method", "path", "token", "status", "slug"),
    [
        ("GET", "/api/v1/me", None, 401, "unauthorized"),
        ("DELETE", "/api/v1/stations/1", "user-token-1", 403, "forbidden"),
        ("GET", "/api/v1/stations/999", None, 404, "not-found"),
        ("GET", "/no/such/path", None, 404, "not-found"),
        ("PATCH", "/api/v1/stations", None, 405, "method-not-allowed"),
        ("DELETE", "/api/v1/stations/1", "admin-token-3", 409, "conflict"),
        ("GET", "/api/v1/stations?page=0", None, 422, "validation-error"),
    ],
)
def test_every_error_is_problem_json(
    client: TestClient, method: str, path: str, token: str | None, status: int, slug: str
) -> None:
    response = client.request(method, path, headers=auth(token) if token else {})
    body = response.json()

    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert body["type"] == f"urn:fuelradar:problem:{slug}"
    assert body["status"] == status
    assert body["request_id"] == response.headers["x-request-id"]


def test_validation_error_does_not_echo_the_input(client: TestClient) -> None:
    response = client.post("/api/v1/users", json={"name": {"secret": "value"}})

    assert response.status_code == 422
    assert "value" not in response.text.replace("validation", "")


@pytest.mark.parametrize(
    ("error", "status"), [(StorageError("file /srv/db"), 503), (RuntimeError("secret"), 500)]
)
def test_failures_hide_details(error: Exception, status: int) -> None:
    app: FastAPI = create_app()

    @app.get("/boom")
    def boom() -> None:
        raise error

    response = TestClient(app, raise_server_exceptions=False).get(
        "/boom", headers={"X-Request-ID": "abc-1"}
    )

    assert response.status_code == status
    assert response.headers["x-request-id"] == "abc-1"
    assert response.json()["request_id"] == "abc-1"
    assert "Traceback" not in response.text
    assert str(error) not in response.text


def test_request_id_is_returned_or_replaced_when_unsafe(client: TestClient) -> None:
    good = client.get("/healthz", headers={"X-Request-ID": "order-42"})
    bad = client.get("/healthz", headers={"X-Request-ID": "x" * 500})
    absent = client.get("/healthz")

    assert good.headers["x-request-id"] == "order-42"
    assert len(bad.headers["x-request-id"]) == 32
    assert absent.headers["x-request-id"] != bad.headers["x-request-id"]


def test_request_log_has_id_and_no_secrets(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    lines: list[str] = []

    class Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            lines.append(self.format(record))

    handler = Collect()
    handler.setFormatter(JsonFormatter())
    logging.getLogger().addHandler(handler)
    caplog.set_level(logging.INFO)
    try:
        client.get("/api/v1/me", headers=auth("user-token-1") | {"X-Request-ID": "r-7"})
    finally:
        logging.getLogger().removeHandler(handler)

    entries = [json.loads(line) for line in lines]
    request = next(e for e in entries if e.get("path") == "/api/v1/me")
    assert (request["request_id"], request["status"], request["level"]) == ("r-7", 200, "INFO")
    assert "user-token-1" not in "".join(lines)
    assert request_id_var.get() is None


def test_formatter_keeps_the_traceback_in_one_line() -> None:
    try:
        raise ValueError("лихо")
    except ValueError:
        record = logging.LogRecord("x", logging.ERROR, "f", 1, "збій", (), sys.exc_info())

    line = JsonFormatter().format(record)

    assert "\n" not in line
    assert "ValueError: лихо" in json.loads(line)["exception"]
