"""Інтерфейс командного рядка. Єдине місце, яке знає про всі шари."""

import argparse
import logging
import time
from collections.abc import Callable
from contextlib import ExitStack
from importlib.metadata import version
from pathlib import Path

from .config import LOG_LEVELS, Settings, load_settings, mask
from .errors import FuelRadarError, SourceError
from .logging_setup import setup
from .services.pipeline import Pipeline, PipelineStats
from .services.ports import PriceSink, Source
from .services.sinks import DryRunSink
from .sources.api import ApiSource
from .sources.csv_file import CsvSource
from .sources.http_client import make_client
from .storage.db import make_engine, make_session_factory
from .storage.migrate import current_revision, prepare_database
from .storage.seed import DEFAULT_FUEL_TYPES
from .storage.sink import SqlPriceSink

logger = logging.getLogger(__name__)

FACTORIES: dict[str, Callable[[Path], Source]] = {
    ".csv": CsvSource,
}


def positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"не ціле число: {text}") from None
    if value < 1:
        raise argparse.ArgumentTypeError("має бути не менше 1")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fuelradar", description="Моніторинг цін на пальне за регіонами"
    )
    parser.add_argument(
        "--log-level",
        choices=list(LOG_LEVELS),
        help="перекриває LOG_LEVEL зі змінних середовища та .env (ставиться перед командою)",
    )
    commands = parser.add_subparsers(dest="command")

    collect_parser = commands.add_parser("collect", help="зібрати ціни з джерел")
    collect_parser.add_argument("paths", nargs="*", type=Path, help="CSV-файли з цінами")
    collect_parser.add_argument("--api-url", help="адреса API (перекриває API_BASE_URL)")
    collect_parser.add_argument(
        "--page-size", type=positive_int, default=100, help="записів на сторінку API"
    )
    collect_parser.add_argument(
        "--every", type=positive_int, metavar="СЕК", help="повторювати збір кожні СЕК секунд"
    )
    collect_parser.add_argument("--db", type=Path, help="файл бази (перекриває DB_PATH)")
    collect_parser.add_argument(
        "--dry-run", action="store_true", help="лише перевірити дані, нічого не записуючи в базу"
    )

    init_parser = commands.add_parser("init-db", help="створити або оновити схему бази")
    init_parser.add_argument("--db", type=Path, help="файл бази (перекриває DB_PATH)")
    return parser


def build_source(path: Path) -> Source:
    try:
        factory = FACTORIES[path.suffix.lower()]
    except KeyError:
        raise SourceError(f"unsupported file type: {path.suffix}") from None
    return factory(path)


def build_sources(args: argparse.Namespace, settings: Settings, stack: ExitStack) -> list[Source]:
    sources = [build_source(path) for path in args.paths]
    base_url = args.api_url or settings.api_base_url
    if base_url:
        logger.info("джерело API: %s (токен %s)", base_url, mask(settings.api_token))
        client = stack.enter_context(make_client(base_url, settings.api_token))
        sources.append(ApiSource(client, page_size=args.page_size))
    if not sources:
        raise SourceError("не вказано жодного джерела: файл CSV або --api-url")
    return sources


def open_sink(db_path: Path, stack: ExitStack) -> PriceSink:
    """Готує базу (міграції, довідник) і повертає приймач, що пише в неї."""
    prepare_database(db_path)
    engine = make_engine(db_path)
    stack.callback(engine.dispose)
    return SqlPriceSink(make_session_factory(engine))


def run_once(args: argparse.Namespace, settings: Settings) -> PipelineStats:
    with ExitStack() as stack:
        sources = build_sources(args, settings, stack)
        sink: PriceSink
        if args.dry_run:
            sink = DryRunSink()
        else:
            db_path = args.db or settings.db_path
            logger.info("база даних: %s", db_path)
            sink = open_sink(db_path, stack)
        return Pipeline(sources, sink, settings.batch_size).run()


def print_summary(stats: PipelineStats, dry_run: bool) -> None:
    print(f"Прочитано записів: {stats.read}")
    print(f"Відхилено: {stats.rejected}")
    print(f"Коректних: {stats.valid}")
    if dry_run:
        print("Запис у базу: вимкнено (--dry-run)")
    else:
        print(f"Дублікатів: {stats.duplicates}")
        print(f"Записано в базу: {stats.saved}")
    for name, count in stats.by_source.items():
        print(f" з {name}: {count}")
    for region, count in stats.by_region.most_common():
        print(f"{region}: {count}")


def collect(
    args: argparse.Namespace,
    settings: Settings,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Один збір або цикл за розкладом (--every); у циклі збій запуску не зупиняє розклад."""
    while True:
        try:
            print_summary(run_once(args, settings), args.dry_run)
        except FuelRadarError as exc:
            if not args.every:
                raise
            logger.error("запуск не вдався: %s", exc)
        if not args.every:
            return
        logger.info("наступний збір через %d с (Ctrl+C — зупинити)", args.every)
        try:
            sleep(args.every)
        except KeyboardInterrupt:
            logger.info("зупинено користувачем")
            return


def init_db(args: argparse.Namespace, settings: Settings) -> None:
    db_path = args.db or settings.db_path
    prepare_database(db_path)
    print(f"База даних: {db_path}")
    print(f"Ревізія схеми: {current_revision(db_path)}")
    print(f"Видів пального в довіднику: {len(DEFAULT_FUEL_TYPES)}")


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings()
        setup(args.log_level or settings.log_level)
        if args.command == "collect":
            collect(args, settings)
        elif args.command == "init-db":
            init_db(args, settings)
        else:
            logger.info("база: %s (токен API %s)", settings.db_path, mask(settings.api_token))
            print(f"FuelRadar {version('fuelradar')} — середовище налаштовано")
    except FuelRadarError as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from exc
    except Exception as exc:
        logger.exception("неочікувана помилка")
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()
