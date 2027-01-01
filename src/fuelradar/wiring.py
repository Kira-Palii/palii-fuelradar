"""Спільне складання приймача цін для CLI та API: ціни, спостереження й сповіщення — разом."""

from collections.abc import Sequence

from sqlalchemy.orm import Session, sessionmaker

from .domain.models import PricePoint
from .services.observations import ObservationReport, ObservationService
from .storage.accounts import SqlAccounts
from .storage.observation_store import SqlObservationStore
from .storage.sink import SqlPriceSink


def make_price_sink(factory: sessionmaker[Session], report: ObservationReport) -> SqlPriceSink:
    def observe(session: Session, inserted: Sequence[PricePoint]) -> None:
        batch = ObservationService(SqlObservationStore(session)).process(inserted)
        report.merge(batch)
        if batch.opened:  # сповіщення підписникам — тією ж транзакцією, що й ціни
            SqlAccounts(session).notify_opened(batch.opened)

    return SqlPriceSink(factory, observer=observe)
