"""Помилки API у форматі RFC 9457 (application/problem+json) зі стабільним полем type."""

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from ..errors import StorageError
from ..logging_setup import request_id_var
from .middleware import HEADER

logger = logging.getLogger(__name__)

MEDIA_TYPE = "application/problem+json"

# Код стану → (стабільний ідентифікатор, заголовок). Ідентифікатори — частина контракту API.
PROBLEMS: dict[int, tuple[str, str]] = {
    400: ("bad-request", "Некоректний запит"),
    401: ("unauthorized", "Потрібна автентифікація"),
    403: ("forbidden", "Недостатньо прав"),
    404: ("not-found", "Ресурс не знайдено"),
    405: ("method-not-allowed", "Метод не підтримується"),
    409: ("conflict", "Конфлікт зі станом ресурсу"),
    422: ("validation-error", "Дані не пройшли перевірку"),
    500: ("internal-error", "Внутрішня помилка"),
    503: ("storage-unavailable", "Сховище недоступне"),
}


class Problem(BaseModel):
    type: str = Field(description="стабільний ідентифікатор класу помилки")
    title: str
    status: int
    detail: str
    instance: str = Field(description="шлях запиту")
    request_id: str | None = None


def problem_type(status: int) -> tuple[str, str]:
    slug, title = PROBLEMS.get(status, ("http-error", HTTPStatus(status).phrase))
    return f"urn:fuelradar:problem:{slug}", title


def problem_body(status: int, detail: str, path: str) -> dict[str, Any]:
    kind, title = problem_type(status)
    return Problem(
        type=kind,
        title=title,
        status=status,
        detail=detail,
        instance=path,
        request_id=request_id_var.get(),
    ).model_dump()


def documented(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Опис помилок із прикладами для специфікації OpenAPI."""
    result: dict[int | str, dict[str, Any]] = {}
    for status in statuses:
        example = problem_body(status, PROBLEMS[status][1].lower(), "/api/v1/...")
        result[status] = {
            "description": PROBLEMS[status][1],
            "content": {MEDIA_TYPE: {"example": example}},
        }
    return result


def install(app: FastAPI) -> None:
    """Реєструє обробники: жодна помилка не виходить назовні в іншому форматі."""

    def respond(
        request: Request,
        status: int,
        detail: str,
        headers: dict[str, str] | None = None,
        **extra: Any,
    ) -> JSONResponse:
        body = problem_body(status, detail, request.url.path) | extra
        return JSONResponse(body, status, headers, media_type=MEDIA_TYPE)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return respond(request, exc.status_code, str(exc.detail), dict(exc.headers or {}))

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = jsonable_encoder(exc.errors(), exclude={"input", "ctx", "url"})
        return respond(request, 422, "параметри або тіло запиту некоректні", errors=errors)

    @app.exception_handler(StorageError)
    @app.exception_handler(SQLAlchemyError)
    async def storage_is_unavailable(request: Request, exc: Exception) -> JSONResponse:
        """Збій сховища — це 503, а не 500: клієнту варто спробувати пізніше."""
        logger.error("сховище недоступне: %s", exc)
        return respond(request, 503, "сховище тимчасово недоступне")

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        """Трасування — лише в журнал. Відповідь іде повз middleware, тому ідентифікатор і
        заголовок відновлюються тут."""
        request_id = str(getattr(request.state, "request_id", ""))
        request_id_var.set(request_id)
        logger.error("неочікувана помилка", exc_info=exc)
        return respond(
            request, 500, "спробуйте пізніше або повідомте request_id", {HEADER: request_id}
        )
