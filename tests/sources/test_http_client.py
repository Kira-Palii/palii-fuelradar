from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from fuelradar.errors import SourceError
from fuelradar.sources.http_client import (
    RetryPolicy,
    get_with_retries,
    make_client,
    retry_after,
)
from tests.sources.helpers import Recorder, client_returning, ok, status

POLICY = RetryPolicy(attempts=4, backoff_base=0.5, backoff_max=8.0, jitter=0.0)


def test_success_is_requested_exactly_once() -> None:
    client, seen = client_returning(ok())
    sleep = Recorder()

    response = get_with_retries(client, "/prices", POLICY, sleep=sleep)

    assert response.status_code == 200
    assert len(seen) == 1
    assert sleep.waits == []


@pytest.mark.parametrize("code", [429, 500, 502, 503, 504])
def test_retryable_status_is_retried(code: int) -> None:
    client, seen = client_returning(status(code), ok())
    sleep = Recorder()

    response = get_with_retries(client, "/prices", POLICY, sleep=sleep)

    assert response.status_code == 200
    assert len(seen) == 2
    assert len(sleep.waits) == 1


@pytest.mark.parametrize("code", [400, 401, 403, 404, 422])
def test_client_errors_are_not_retried(code: int) -> None:
    client, seen = client_returning(status(code))
    sleep = Recorder()

    with pytest.raises(SourceError, match=str(code)):
        get_with_retries(client, "/prices", POLICY, sleep=sleep)

    assert len(seen) == 1
    assert sleep.waits == []


def test_transport_errors_are_retried_and_cause_is_kept() -> None:
    client, seen = client_returning(httpx.ConnectError("down"))
    sleep = Recorder()

    with pytest.raises(SourceError) as info:
        get_with_retries(client, "/prices", POLICY, sleep=sleep)

    assert isinstance(info.value.__cause__, httpx.ConnectError)
    assert len(seen) == 4
    assert sleep.waits == [0.5, 1.0, 2.0]


def test_exhausted_status_error_names_the_code() -> None:
    client, seen = client_returning(status(503))

    with pytest.raises(SourceError, match="503"):
        get_with_retries(client, "/prices", POLICY, sleep=Recorder())

    assert len(seen) == 4


def test_backoff_grows_exponentially() -> None:
    client, _ = client_returning(status(500), status(500), ok())
    sleep = Recorder()

    get_with_retries(client, "/prices", POLICY, sleep=sleep)

    assert sleep.waits == [0.5, 1.0]


def test_backoff_is_capped() -> None:
    policy = RetryPolicy(attempts=6, backoff_base=0.5, backoff_max=2.0, jitter=0.0)
    client, _ = client_returning(status(500))
    sleep = Recorder()

    with pytest.raises(SourceError):
        get_with_retries(client, "/prices", policy, sleep=sleep)

    assert sleep.waits == [0.5, 1.0, 2.0, 2.0, 2.0]


def test_jitter_stays_within_bounds() -> None:
    policy = RetryPolicy(backoff_base=0.5, jitter=0.1)

    assert all(0.5 <= policy.delay(1) <= 0.55 for _ in range(100))


def test_retry_after_seconds_beats_own_backoff() -> None:
    client, _ = client_returning(status(429, {"Retry-After": "3"}), ok())
    sleep = Recorder()

    get_with_retries(client, "/prices", POLICY, sleep=sleep)

    assert sleep.waits == [3.0]


def test_retry_after_http_date() -> None:
    moment = datetime.now(UTC) + timedelta(seconds=30)
    response = status(503, {"Retry-After": format_datetime(moment, usegmt=True)})

    wait = retry_after(response)

    assert wait is not None
    assert 0 < wait <= 30


def test_retry_after_absent_or_garbage_is_none() -> None:
    assert retry_after(status(429)) is None
    assert retry_after(status(429, {"Retry-After": "soon"})) is None


def test_garbage_retry_after_falls_back_to_backoff() -> None:
    client, _ = client_returning(status(429, {"Retry-After": "soon"}), ok())
    sleep = Recorder()

    get_with_retries(client, "/prices", POLICY, sleep=sleep)

    assert sleep.waits == [0.5]


def test_too_long_retry_after_is_an_error() -> None:
    client, seen = client_returning(status(429, {"Retry-After": "300"}), ok())
    sleep = Recorder()

    with pytest.raises(SourceError, match="чекати"):
        get_with_retries(client, "/prices", POLICY, sleep=sleep)

    assert len(seen) == 1
    assert sleep.waits == []


def test_params_are_sent() -> None:
    client, seen = client_returning(ok())

    get_with_retries(client, "/prices", POLICY, params={"page": 2}, sleep=Recorder())

    assert seen[0].url.params["page"] == "2"


def test_token_is_sent_as_bearer_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok()

    client = make_client("http://api.test", "secret-4417", transport=httpx.MockTransport(handler))
    client.get("/prices")

    assert seen[0].headers["Authorization"] == "Bearer secret-4417"


def test_no_token_means_no_authorization_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok()

    client = make_client("http://api.test", transport=httpx.MockTransport(handler))
    client.get("/prices")

    assert "Authorization" not in seen[0].headers
