"""Служба спостережень: застосовує правила домену до нових вимірювань."""

import logging
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import groupby
from operator import attrgetter

from ..domain.models import PricePoint
from ..domain.observation import Event, Observation, Pair, advance
from .ports import ObservationStore

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ObservationReport:
    opened: list[Observation] = field(default_factory=list)
    closed: list[Observation] = field(default_factory=list)

    def merge(self, other: "ObservationReport") -> None:
        self.opened.extend(other.opened)
        self.closed.extend(other.closed)


class ObservationService:
    def __init__(self, store: ObservationStore) -> None:
        self._store = store

    def process(self, points: Sequence[PricePoint]) -> ObservationReport:
        """Обробляє щойно записані вимірювання. Дані пари мають надходити за часом.

        Викликати слід лише для нових точок: повторна обробка тих самих вимірювань
        зарахувала б їх у лічильник норми вдруге.
        """
        report = ObservationReport()
        if not points:
            return report
        thresholds = self._store.thresholds()
        by_pair: dict[Pair, list[PricePoint]] = defaultdict(list)
        for point in points:
            by_pair[(point.station_code, point.fuel_code)].append(point)
        open_before = self._store.open_observations(by_pair.keys())
        for pair, items in by_pair.items():
            items.sort(key=attrgetter("collected_at"))
            self._run_pair(items, open_before.get(pair), thresholds, report)
        return report

    def rebuild(self) -> ObservationReport:
        """Рахує всі спостереження заново за історією вимірювань."""
        self._store.clear()
        thresholds = self._store.thresholds()
        report = ObservationReport()
        history = groupby(self._store.history(), key=lambda p: (p.station_code, p.fuel_code))
        for _pair, group in history:
            self._run_pair(list(group), None, thresholds, report)
        return report

    def _run_pair(
        self,
        items: Sequence[PricePoint],
        start: Observation | None,
        thresholds: Mapping[str, int],
        report: ObservationReport,
    ) -> None:
        current = start
        for point in items:
            current, event = advance(current, point, thresholds[point.fuel_code])
            if current is None:
                continue
            if event is Event.OPENED:
                report.opened.append(current)
                logger.debug("відкрито: %s %s", current.station_code, current.fuel_code)
            elif event is Event.CLOSED:
                self._store.save(current)
                report.closed.append(current)
                logger.debug("закрито: %s %s", current.station_code, current.fuel_code)
                current = None
        if current is not None and current != start:
            self._store.save(current)
