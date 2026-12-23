"""Інтерфейс командного рядка. Єдине місце, яке знає про всі шари."""

import argparse
import logging
from importlib.metadata import version

from .config import LOG_LEVELS, load_settings, mask
from .errors import FuelRadarError
from .logging_setup import setup

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fuelradar", description="Моніторинг цін на пальне за регіонами"
    )
    parser.add_argument(
        "--log-level",
        choices=list(LOG_LEVELS),
        help="перекриває LOG_LEVEL зі змінних середовища та .env",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings()
        setup(args.log_level or settings.log_level)
        logger.info("база: %s (токен API %s)", settings.db_path, mask(settings.api_token))
        print(f"FuelRadar {version('fuelradar')} — середовище налаштовано")
    except FuelRadarError as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
