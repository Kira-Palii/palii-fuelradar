"""Фабрика застосунку FastAPI: маршрути, обробники помилок, життєвий цикл."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version

from fastapi import FastAPI

from ..logging_setup import setup
from ..security import hash_token
from ..storage.accounts import SqlAccounts
from ..storage.db import make_session_factory
from ..storage.migrate import prepare_database
from .deps import get_engine, get_settings
from .middleware import RequestIdMiddleware
from .problems import documented, install
from .routes import account, admin, public, system

DESCRIPTION = """
Моніторинг цін на пальне за регіонами.

* **Гість** бачить поточні ціни, історію й аналітику та може зареєструватися
  (`POST /api/v1/users`).
* **Користувач** (заголовок `Authorization: Bearer <токен>`) веде підписки й бачить журнал
  спостережень та сповіщення.
* **Адміністратор** веде довідники АЗС і видів пального з пороговими цінами та може додати ціну вручну.

Усі ціни у відповідях — у гривнях за літр, час — UTC. Помилки мають
формат `application/problem+json` (RFC 9457) зі стабільним полем `type`.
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
        responses=documented(422, 500, 503),
    )
    for router in (system, public, account, admin):
        app.include_router(router)

    install(app)
    app.add_middleware(RequestIdMiddleware)

    return app


app = create_app()
