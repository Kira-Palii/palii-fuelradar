"""Типізована конфігурація: значення з .env, змінних середовища або за замовчуванням."""

from pathlib import Path

from pydantic import Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .errors import ConfigError

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    api_base_url: str = ""
    api_token: str = ""
    admin_token: str = Field(default="", description="токен адміністратора для розгорнутої версії")
    db_path: Path = Path("data/fuelradar.db")
    log_level: str = "INFO"
    batch_size: int = Field(default=500, gt=0)

    @field_validator("admin_token")
    @classmethod
    def strong_enough(cls, value: str) -> str:
        if value and len(value) < 16:
            raise ValueError("must be at least 16 characters")
        return value

    @field_validator("log_level")
    @classmethod
    def known_level(cls, value: str) -> str:
        level = value.upper()
        if level not in LOG_LEVELS:
            raise ValueError(f"must be one of {', '.join(LOG_LEVELS)}")
        return level


def load_settings() -> Settings:
    """Читає налаштування; некоректні значення стають ConfigError із назвами полів."""
    try:
        return Settings()
    except ValidationError as exc:
        fields = ", ".join(str(err["loc"][0]) for err in exc.errors())
        raise ConfigError(f"invalid configuration: {fields}") from exc


def mask(secret: str) -> str:
    """Лишає видимими лише останні чотири символи."""
    if len(secret) <= 4:
        return "****"
    return "*" * (len(secret) - 4) + secret[-4:]
