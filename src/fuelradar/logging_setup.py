"""Налаштування журналювання: викликається один раз, у точці входу."""

import logging
import sys

# Бібліотеки, які на рівні INFO пишуть рядок на кожен HTTP-запит.
NOISY_LOGGERS = ("httpx", "httpcore", "alembic")


def setup(level: str = "INFO") -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)-8s %(name)s | %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
