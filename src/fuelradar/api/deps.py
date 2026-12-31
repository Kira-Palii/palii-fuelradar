"""Залежності веб-частини: композиційний корінь API (так само, як cli.py для командного рядка).

Що скільки живе: налаштування й двигун бази — весь процес, сесія — один запит.
"""

from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from ..config import Settings, load_settings
from ..security import hash_token
from ..services.ports import AccountStore, PriceQueries
from ..services.read_models import UserRecord
from ..storage.accounts import SqlAccounts
from ..storage.db import make_engine, make_session_factory
from ..storage.queries import SqlPriceQueries

bearer = HTTPBearer(auto_error=False, description="Токен, який видає `fuelradar create-user`")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Налаштування читаються один раз на процес."""
    return load_settings()


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Двигун бази — один на процес: він тримає пул з'єднань."""
    return make_engine(get_settings().db_path, shared_threads=True)


def get_session() -> Iterator[Session]:
    """Сесія живе рівно один запит і закривається після відповіді."""
    session = make_session_factory(get_engine())()
    try:
        yield session
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_session)]


def get_queries(session: SessionDep) -> PriceQueries:
    return SqlPriceQueries(session)


def get_accounts(session: SessionDep) -> AccountStore:
    return SqlAccounts(session)


Queries = Annotated[PriceQueries, Depends(get_queries)]
Accounts = Annotated[AccountStore, Depends(get_accounts)]


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    accounts: Accounts,
) -> UserRecord:
    """Користувач за токеном із заголовка Authorization: Bearer <токен>."""
    challenge = {"WWW-Authenticate": "Bearer"}
    if credentials is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "потрібен токен: заголовок Authorization: Bearer <токен>",
            headers=challenge,
        )
    user = accounts.user_by_token_hash(hash_token(credentials.credentials))
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "невірний токен", headers=challenge)
    return user


CurrentUser = Annotated[UserRecord, Depends(current_user)]


def admin_user(user: CurrentUser) -> UserRecord:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "потрібні права адміністратора")
    return user


AdminUser = Annotated[UserRecord, Depends(admin_user)]
