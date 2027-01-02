"""Джерело: HTTP-API цін, читання сторінка за сторінкою."""

import logging
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from ..errors import SourceError
from .http_client import RetryPolicy, get_with_retries

logger = logging.getLogger(__name__)

MAX_PAGES = 1000


def parse_items(path: str, response: httpx.Response) -> list[dict[str, Any]]:
    """Список записів із відповіді; будь-яка інша структура — помилка джерела."""
    try:
        payload: Any = response.json()
    except ValueError as exc:
        raise SourceError(f"{path}: відповідь не є JSON") from exc
    if isinstance(payload, dict):
        payload = payload.get("items")
    if not isinstance(payload, list) or not all(isinstance(item, dict) for item in payload):
        raise SourceError(f"{path}: неочікувана структура відповіді")
    items: list[dict[str, Any]] = payload
    return items


class ApiSource:
    """Читає записи сторінками, доки сервер їх віддає. Лишається ледачим."""

    name = "api"

    def __init__(
        self,
        client: httpx.Client,
        *,
        path: str = "/prices",
        page_size: int = 100,
        policy: RetryPolicy | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self._path = path
        self._page_size = page_size
        self._policy = policy or RetryPolicy()
        self._sleep = sleep

    def read(self) -> Iterator[dict[str, Any]]:
        for page in range(1, MAX_PAGES + 1):
            items = self._fetch_page(page)
            if not items:
                logger.info("сторінка %d порожня, читання завершено", page)
                return
            logger.debug("сторінка %d: %d записів", page, len(items))
            yield from items
        raise SourceError(f"перевищено межу в {MAX_PAGES} сторінок")

    def _fetch_page(self, page: int) -> list[dict[str, Any]]:
        response = get_with_retries(
            self._client,
            self._path,
            self._policy,
            params={"page": page, "per_page": self._page_size},
            sleep=self._sleep,
        )
        return parse_items(self._path, response)
