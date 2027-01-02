"""Журналювання: JSON-рядок на подію й наскрізний ідентифікатор запиту."""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime

# Бібліотеки, які на рівні INFO пишуть рядок на кожен HTTP-запит.
NOISY_LOGGERS = ("httpx", "httpcore", "alembic")

# Контекст свій у кожного запиту: паралельні запити не плутають ідентифікатори.
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


class JsonFormatter(logging.Formatter):
    """Один запис журналу — один JSON-об'єкт в одному рядку."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = request_id_var.get()
        if request_id is not None:
            entry["request_id"] = request_id
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def setup(level: str = "INFO") -> None:
    """Викликається один раз, у точці входу. Журнал іде в stderr, результат команд — у stdout."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level.upper(), handlers=[handler])
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
