"""Фабрика застосунку FastAPI: маршрути, обробники помилок, життєвий цикл."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from ..errors import StorageError
from ..logging_setup import setup
from ..security import hash_token
from ..storage.accounts import SqlAccounts
from ..storage.db import make_session_factory
from ..storage.migrate import prepare_database
from .deps import get_engine, get_settings
from .routes import account, admin, public, system

logger = logging.getLogger(__name__)

DESCRIPTION = """
Моніторинг цін на пальне за регіонами.

* **Гість** бачить поточні ціни, історію й аналітику та може зареєструватися
  (`POST /api/v1/users`).
* **Користувач** (заголовок `Authorization: Bearer <токен>`) веде підписки й бачить журнал
  спостережень та сповіщення.
* **Адміністратор** веде довідник видів пального з пороговими цінами й може додати ціну вручну.

Усі ціни у відповідях — у гривнях за літр, час — UTC.
"""


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Під час старту готує базу: міграції й довідник пального."""
    settings = get_settings()
    setup(settings.log_level)
    prepare_database(settings.db_path)
    if settings.admin_token:
        with make_session_factory(get_engine())() as session:
            SqlAccounts(session).ensure_admin(hash_token(settings.admin_token))
    yield


def create_app() -> FastAPI:
    """Фабрика, а не глобальний об'єкт: тест збирає власний застосунок зі своїми залежностями."""
    app = FastAPI(
        title="FuelRadar API",
        version=version("fuelradar"),
        description=DESCRIPTION,
        lifespan=lifespan,
    )
    for router in (system, public, account, admin):
        app.include_router(router)

    @app.exception_handler(StorageError)
    @app.exception_handler(SQLAlchemyError)
    def storage_is_unavailable(request: Request, exc: Exception) -> JSONResponse:
        """Збій сховища — це 503, а не 500: клієнту варто спробувати пізніше."""
        logger.error("сховище недоступне: %s", exc)
        return JSONResponse(status_code=503, content={"detail": "сховище тимчасово недоступне"})

    return app


app = create_app()
