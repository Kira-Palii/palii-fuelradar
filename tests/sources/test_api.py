from typing import Any

import httpx
import pytest

from fuelradar.errors import SourceError
from fuelradar.sources import api as api_module
from fuelradar.sources.api import ApiSource
from fuelradar.sources.http_client import RetryPolicy
from tests.sources.helpers import Recorder, client_returning, ok

FAST = RetryPolicy(attempts=2, jitter=0.0)


def items(count: int, start: int = 0) -> list[dict[str, Any]]:
    return [{"station_code": f"S{start + n}"} for n in range(count)]


def page(*records: dict[str, Any]) -> httpx.Response:
    return ok({"items": list(records)})


def source(client: httpx.Client, **kwargs: Any) -> ApiSource:
    return ApiSource(client, policy=FAST, sleep=Recorder(), **kwargs)


def test_reads_pages_until_an_empty_one_in_order() -> None:
    client, seen = client_returning(
        page(*items(2, 0)), page(*items(2, 2)), page(*items(1, 4)), page()
    )

    result = list(source(client).read())

    assert [row["station_code"] for row in result] == ["S0", "S1", "S2", "S3", "S4"]
    assert len(seen) == 4


def test_pages_and_page_size_are_sent_as_query() -> None:
    client, seen = client_returning(page(*items(1)), page())

    list(source(client, page_size=50).read())

    assert [(r.url.params["page"], r.url.params["per_page"]) for r in seen] == [
        ("1", "50"),
        ("2", "50"),
    ]


def test_plain_list_payload_is_accepted() -> None:
    client, _ = client_returning(ok(items(2)), ok([]))

    assert len(list(source(client).read())) == 2


@pytest.mark.parametrize("payload", [{"data": []}, "text", {"items": "x"}, [1, 2], {"items": [1]}])
def test_unexpected_structure_is_an_error(payload: Any) -> None:
    client, _ = client_returning(httpx.Response(200, json=payload))

    with pytest.raises(SourceError, match="структура"):
        list(source(client).read())


def test_invalid_json_is_wrapped() -> None:
    client, _ = client_returning(httpx.Response(200, text="це не JSON"))

    with pytest.raises(SourceError, match="JSON") as info:
        list(source(client).read())

    assert isinstance(info.value.__cause__, ValueError)


def test_reading_is_lazy() -> None:
    client, seen = client_returning(page(*items(2, 0)), page(*items(2, 2)), page())

    first = next(iter(source(client).read()))

    assert first["station_code"] == "S0"
    assert len(seen) == 1


def test_page_limit_stops_an_endless_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_module, "MAX_PAGES", 3)
    client, seen = client_returning(page(*items(1)))  # сервер завжди віддає одну й ту саму сторінку

    with pytest.raises(SourceError, match="межу"):
        list(source(client).read())

    assert len(seen) == 3


def test_network_failure_is_wrapped_into_source_error() -> None:
    client, _ = client_returning(httpx.ConnectError("down"))

    with pytest.raises(SourceError) as info:
        list(source(client).read())

    assert isinstance(info.value.__cause__, httpx.ConnectError)


def test_error_status_is_wrapped_into_source_error() -> None:
    client, seen = client_returning(httpx.Response(401))

    with pytest.raises(SourceError, match="401"):
        list(source(client).read())

    assert len(seen) == 1
