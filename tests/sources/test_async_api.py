import asyncio
from collections.abc import Callable

import httpx
import pytest

from fuelradar.errors import SourceError
from fuelradar.sources.async_api import AsyncApiSource
from fuelradar.sources.http_client import RetryPolicy, make_async_client


async def no_sleep(_seconds: float) -> None:
    return None


def source(handler: Callable[[httpx.Request], object], concurrency: int = 3) -> AsyncApiSource:
    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://api.test")  # type: ignore[arg-type]

    return AsyncApiSource(
        factory, page_size=2, concurrency=concurrency, policy=RetryPolicy(2), sleep=no_sleep
    )


def page_of(request: httpx.Request) -> int:
    return int(request.url.params["page"])


def test_order_is_kept_and_concurrency_is_limited() -> None:
    active = peak = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.005 if page_of(request) % 2 else 0.001)
        active -= 1
        page = page_of(request)
        return httpx.Response(200, json=[{"n": page}] if page <= 8 else [])

    assert [item["n"] for item in source(handler).read()] == list(range(1, 9))
    assert peak == 3


def test_temporary_failure_is_retried() -> None:
    failed: set[int] = set()

    def handler(request: httpx.Request) -> httpx.Response:
        page = page_of(request)
        if page not in failed:
            failed.add(page)
            if page == 1:
                raise httpx.ConnectError("down")
            return httpx.Response(503)
        return httpx.Response(200, json=[{"n": page}] if page == 1 else [])

    assert [item["n"] for item in source(handler).read()] == [1]


@pytest.mark.parametrize("status", [404, 500])
def test_permanent_failure_is_a_source_error(status: int) -> None:
    with pytest.raises(SourceError):
        list(source(lambda _request: httpx.Response(status)).read())


def test_client_sends_the_token() -> None:
    client = make_async_client("http://api.test", "secret")

    assert client.headers["Authorization"] == "Bearer secret"
