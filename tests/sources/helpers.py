"""Підробки для тестів HTTP: відповіді з коду тесту й лічильник «сну»."""

import httpx

Item = httpx.Response | Exception


def client_returning(*items: Item) -> tuple[httpx.Client, list[httpx.Request]]:
    """Клієнт без мережі: віддає відповіді по черзі, а після останньої повторює її."""
    queue = list(items)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://api.test")
    return client, seen


def status(code: int, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(code, headers=headers)


def ok(payload: object = None) -> httpx.Response:
    return httpx.Response(200, json=[] if payload is None else payload)


class Recorder:
    """Замість справжнього очікування запам'ятовує, скільки б ми спали."""

    def __init__(self) -> None:
        self.waits: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)
