"""Конвеєр: джерело → валідація → пакети → приймач. Нічого не знає про конкретні джерела."""

import logging
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import batched
from typing import Any

from pydantic import ValidationError

from ..domain.models import PricePoint
from .ports import PriceSink, Source
from .schemas import PriceIn, describe_error

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PipelineStats:
    read: int = 0
    rejected: int = 0
    valid: int = 0
    saved: int = 0
    by_source: Counter[str] = field(default_factory=Counter)
    by_region: Counter[str] = field(default_factory=Counter)

    @property
    def duplicates(self) -> int:
        """Коректні записи, які приймач не вважає новими."""
        return self.valid - self.saved


class Pipeline:
    def __init__(self, sources: Sequence[Source], sink: PriceSink, batch_size: int = 500) -> None:
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        self._sources = sources
        self._sink = sink
        self._batch_size = batch_size

    def run(self) -> PipelineStats:
        stats = PipelineStats()
        logger.info("старт: джерел %d, розмір пакета %d", len(self._sources), self._batch_size)
        try:
            for source in self._sources:
                points = self._parse(source, stats)
                for batch in batched(points, self._batch_size):
                    stats.saved += self._sink.save_batch(batch)
        finally:
            self._sink.flush()
        logger.info(
            "готово: прочитано %d, відхилено %d, нових %d, дублікатів %d",
            stats.read,
            stats.rejected,
            stats.saved,
            stats.duplicates,
        )
        if stats.rejected:
            logger.warning("відхилено записів: %d", stats.rejected)
        return stats

    def _parse(self, source: Source, stats: PipelineStats) -> Iterator[PricePoint]:
        for raw in source.read():
            stats.read += 1
            point, reason = self._validate(raw)
            if point is None:
                stats.rejected += 1
                self._sink.reject(source.name, raw, reason)
                continue
            stats.valid += 1
            stats.by_source[source.name] += 1
            stats.by_region[point.region] += 1
            yield point

    @staticmethod
    def _validate(raw: Mapping[str, Any]) -> tuple[PricePoint | None, str]:
        try:
            return PriceIn.model_validate(raw).to_domain(), ""
        except ValidationError as exc:
            return None, describe_error(exc)
        except ValueError as exc:  # інваріант домену, який не зловила модель межі
            return None, str(exc)
