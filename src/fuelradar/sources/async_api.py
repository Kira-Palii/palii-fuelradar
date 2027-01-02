"""Асинхронне джерело: сторінки API читаються паралельно, але не більше ніж N одночасно."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterator
from typing import Any

import httpx

from ..errors import SourceError
from .api import MAX_PAGES, parse_items
from .http_client import RETRYABLE_STATUS, RetryPolicy, retry_after

logger = logging.getLogger(__name__)

Sleep = Callable[[float], Awaitable[None]]


class AsyncApiSource:
    """Читає сторінки вікнами: у пам'яті водночас не більше одного вікна, порядок збережено."""

    name = "api"

    def __init__(
        self,
        make_client: Callable[[], httpx.AsyncClient],
        *,
        path: str = "/prices",
        page_size: int = 100,
        concurrency: int = 5,
        policy: RetryPolicy | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._make_client = make_client
        self._path = path
        self._page_size = page_size
        self._concurrency = concurrency
        self._policy = policy or RetryPolicy()
        self._sleep = sleep

    def read(self) -> Iterator[dict[str, Any]]:
        """Синхронний генератор: конвеєр не знає, що всередині працює asyncio."""
        window = self._concurrency * 2
        with asyncio.Runner() as runner:
            client = self._make_client()
            try:
                for first in range(1, MAX_PAGES + 1, window):
                    for items in runner.run(self._window(client, first, window)):
                        if not items:
                            return
                        yield from items
            finally:
                runner.run(client.aclose())
        raise SourceError(f"перевищено межу в {MAX_PAGES} сторінок")

    async def _window(
        self, client: httpx.AsyncClient, first: int, size: int
    ) -> list[list[dict[str, Any]]]:
        semaphore = asyncio.Semaphore(self._concurrency)

        async def limited(page: int) -> list[dict[str, Any]]:
            async with semaphore:
                return await self._page(client, page)

        try:
            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(limited(page)) for page in range(first, first + size)]
        except* SourceError as errors:
            raise errors.exceptions[0] from None
        return [task.result() for task in tasks]

    async def _page(self, client: httpx.AsyncClient, page: int) -> list[dict[str, Any]]:
        policy = self._policy
        reason = ""
        for attempt in range(1, policy.attempts + 1):
            wait = policy.delay(attempt)
            try:
                response = await client.get(
                    self._path, params={"page": page, "per_page": self._page_size}
                )
            except httpx.TransportError as exc:
                reason = type(exc).__name__
            else:
                if response.status_code not in RETRYABLE_STATUS:
                    if response.is_error:
                        raise SourceError(f"{self._path} -> HTTP {response.status_code}")
                    return parse_items(self._path, response)
                reason = f"HTTP {response.status_code}"
                wait = min(retry_after(response) or wait, policy.max_retry_after)
            logger.warning("сторінка %d: %s, спроба %d", page, reason, attempt)
            if attempt < policy.attempts:
                await self._sleep(wait)
        raise SourceError(f"{self._path}: вичерпано {policy.attempts} спроб ({reason})")
