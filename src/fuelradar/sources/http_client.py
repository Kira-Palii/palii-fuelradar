"""HTTP-клієнт: таймаути, експоненційна витримка з випадковим зсувом, Retry-After."""

import logging
import random
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from ..errors import SourceError

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = httpx.Timeout(connect=3.0, read=10.0, write=10.0, pool=3.0)
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Скільки разів пробувати і скільки чекати між спробами."""

    attempts: int = 4
    backoff_base: float = 0.5
    backoff_max: float = 8.0
    jitter: float = 0.1
    max_retry_after: float = 60.0

    def delay(self, attempt: int) -> float:
        """Експоненційна витримка (0,5 с, 1 с, 2 с, ...) з невеликим випадковим зсувом."""
        raw: float = min(self.backoff_base * 2.0 ** (attempt - 1), self.backoff_max)
        return raw + random.uniform(0.0, self.jitter * raw)


def make_client(
    base_url: str, token: str = "", *, transport: httpx.BaseTransport | None = None
) -> httpx.Client:
    """Один клієнт на весь прогін: з'єднання перевикористовуються."""
    headers = {"Accept": "application/json", "User-Agent": "fuelradar/0.1"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.Client(
        base_url=base_url, headers=headers, timeout=DEFAULT_TIMEOUT, transport=transport
    )


def make_async_client(base_url: str, token: str = "") -> httpx.AsyncClient:
    """Асинхронний близнюк make_client: ті самі заголовки й таймаути."""
    headers = {"Accept": "application/json", "User-Agent": "fuelradar/0.1"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.AsyncClient(base_url=base_url, headers=headers, timeout=DEFAULT_TIMEOUT)


def retry_after(response: httpx.Response) -> float | None:
    """Скільки секунд просить зачекати сервер (форма «секунди» або «дата»)."""
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0.0, (moment - datetime.now(UTC)).total_seconds())


def get_with_retries(
    client: httpx.Client,
    url: str,
    policy: RetryPolicy,
    params: Mapping[str, str | int] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """GET із повторами: повторюються лише мережеві збої, 429 і 5xx."""
    last_error: Exception | None = None
    last_status: int | None = None
    for attempt in range(1, policy.attempts + 1):
        try:
            response = client.get(url, params=params)
        except httpx.TransportError as exc:
            last_error, last_status = exc, None
            logger.warning(
                "%s: мережева помилка %s, спроба %d з %d",
                url,
                type(exc).__name__,
                attempt,
                policy.attempts,
            )
            if attempt == policy.attempts:
                break
            sleep(policy.delay(attempt))
            continue

        if response.status_code not in RETRYABLE_STATUS:
            if response.is_error:
                raise SourceError(f"{url} -> HTTP {response.status_code}")
            return response

        last_error, last_status = None, response.status_code
        logger.warning(
            "%s: HTTP %d, спроба %d з %d", url, response.status_code, attempt, policy.attempts
        )
        if attempt == policy.attempts:
            break
        wait = retry_after(response)
        if wait is None:
            wait = policy.delay(attempt)
        elif wait > policy.max_retry_after:
            raise SourceError(
                f"{url}: сервер просить чекати {wait:.0f} с, "
                f"це більше за межу {policy.max_retry_after:.0f} с"
            )
        sleep(wait)

    detail = f"останній HTTP {last_status}" if last_status else "мережева помилка"
    raise SourceError(f"{url}: вичерпано {policy.attempts} спроб ({detail})") from last_error
