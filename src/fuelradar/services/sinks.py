"""Прості приймачі результату, які не потребують бази даних."""

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from ..domain.models import PricePoint

logger = logging.getLogger(__name__)


class DryRunSink:
    """Нічого не зберігає: для перевірки джерел і валідації без бази."""

    def save_batch(self, points: Sequence[PricePoint]) -> int:
        return len(points)

    def reject(self, source: str, raw: Mapping[str, Any], reason: str) -> None:
        logger.debug("відхилено (%s): %s", source, reason)

    def flush(self) -> None:
        """Нічого накопичувати не потрібно."""
