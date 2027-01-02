"""Інтерфейс командного рядка. Єдине місце, яке знає про всі шари."""

import argparse
import csv
import logging
import os
import time
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import partial
from importlib.metadata import version
from pathlib import Path

from .config import LOG_LEVELS, Settings, load_settings, mask
from .domain.parsing import normalize_fuel
from .errors import FuelRadarError, SourceError, StorageError
from .logging_setup import setup
from .security import hash_token, new_token
from .services.observations import ObservationReport, ObservationService
from .services.pipeline import Pipeline, PipelineStats
from .services.ports import PriceSink, Source
from .services.report import build_report
from .services.sinks import DryRunSink
from .sources.api import ApiSource
from .sources.async_api import AsyncApiSource
from .sources.csv_file import CsvSource
from .sources.http_client import make_async_client, make_client
from .storage.accounts import SqlAccounts
from .storage.backup import backup, restore
from .storage.db import make_engine, make_session_factory, session_scope
from .storage.migrate import current_revision, prepare_database
from .storage.observation_store import SqlObservationStore
from .storage.queries import SqlPriceQueries
from .storage.seed import DEFAULT_FUEL_TYPES
from .wiring import make_price_sink

logger = logging.getLogger(__name__)

# Навчальний набір цін лежить у корені проєкту, поруч із каталогом міграцій.
SEED_FILE = Path(__file__).resolve().parents[2] / "seeds" / "prices.csv"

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
        "--concurrency",
        type=positive_int,
        default=1,
        help="скільки сторінок API читати одночасно (1 — послідовно)",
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

    seed_parser = commands.add_parser(
        "seed", help="створити базу й наповнити її навчальним набором цін"
    )
    seed_parser.add_argument("--db", type=Path, help="файл бази (перекриває DB_PATH)")

    rebuild_parser = commands.add_parser(
        "rebuild-observations", help="перерахувати всі спостереження за історією цін"
    )
    rebuild_parser.add_argument("--db", type=Path, help="файл бази (перекриває DB_PATH)")

    report_parser = commands.add_parser("report", help="звіт: ціни й перевищення за областями")
    report_parser.add_argument("--fuel", default="A95", help="вид пального: A95, A92, DP, LPG")
    report_parser.add_argument("--year", type=positive_int, help="рік для діб перевищення")
    report_parser.add_argument("--csv", type=Path, help="записати звіт у CSV-файл")
    report_parser.add_argument("--db", type=Path, help="файл бази (перекриває DB_PATH)")

    for name, text in (
        ("backup", "зберегти резервну копію бази"),
        ("restore", "відновити базу з копії"),
    ):
        copy_parser = commands.add_parser(name, help=text)
        copy_parser.add_argument("file", type=Path, help="файл резервної копії")
        copy_parser.add_argument("--db", type=Path, help="файл бази (перекриває DB_PATH)")

    user_parser = commands.add_parser("create-user", help="створити користувача й видати токен")
    user_parser.add_argument("name", help="ім'я користувача")
    user_parser.add_argument("--admin", action="store_true", help="дати права адміністратора")
    user_parser.add_argument("--db", type=Path, help="файл бази (перекриває DB_PATH)")

    serve_parser = commands.add_parser("serve", help="запустити HTTP-API")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=positive_int, default=8000)
    serve_parser.add_argument("--reload", action="store_true", help="перезапуск при зміні коду")
    serve_parser.add_argument("--db", type=Path, help="файл бази (перекриває DB_PATH)")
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
        if args.concurrency > 1:
            sources.append(
                AsyncApiSource(
                    partial(make_async_client, base_url, settings.api_token),
                    page_size=args.page_size,
                    concurrency=args.concurrency,
                )
            )
        else:
            client = stack.enter_context(make_client(base_url, settings.api_token))
            sources.append(ApiSource(client, page_size=args.page_size))
    if not sources:
        raise SourceError("не вказано жодного джерела: файл CSV або --api-url")
    return sources


@dataclass(slots=True)
class RunResult:
    stats: PipelineStats
    observations: ObservationReport | None  # None у режимі --dry-run


def open_sink(db_path: Path, stack: ExitStack, report: ObservationReport) -> PriceSink:
    """Готує базу (міграції, довідник) і повертає приймач: ціни й спостереження — разом."""
    prepare_database(db_path)
    engine = make_engine(db_path)
    stack.callback(engine.dispose)

    return make_price_sink(make_session_factory(engine), report)


def run_once(args: argparse.Namespace, settings: Settings) -> RunResult:
    with ExitStack() as stack:
        sources = build_sources(args, settings, stack)
        report = ObservationReport()
        sink: PriceSink
        if args.dry_run:
            sink = DryRunSink()
        else:
            db_path = args.db or settings.db_path
            logger.info("база даних: %s", db_path)
            sink = open_sink(db_path, stack, report)
        stats = Pipeline(sources, sink, settings.batch_size).run()
        return RunResult(stats, None if args.dry_run else report)


def print_summary(result: RunResult) -> None:
    stats = result.stats
    print(f"Прочитано записів: {stats.read}")
    print(f"Відхилено: {stats.rejected}")
    print(f"Коректних: {stats.valid}")
    if result.observations is None:
        print("Запис у базу: вимкнено (--dry-run)")
    else:
        print(f"Дублікатів: {stats.duplicates}")
        print(f"Записано в базу: {stats.saved}")
        print(f"Спостережень відкрито: {len(result.observations.opened)}")
        print(f"Спостережень закрито: {len(result.observations.closed)}")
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
            print_summary(run_once(args, settings))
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


def seed(args: argparse.Namespace, settings: Settings) -> None:
    """База з нуля однією командою: міграції, довідник і ціни. Повторний запуск безпечний."""
    db_path = args.db or settings.db_path
    report = ObservationReport()
    with ExitStack() as stack:
        sink = open_sink(db_path, stack, report)
        stats = Pipeline([CsvSource(SEED_FILE)], sink, settings.batch_size).run()
    print(f"База даних: {db_path}")
    print_summary(RunResult(stats, report))


def rebuild_observations(args: argparse.Namespace, settings: Settings) -> None:
    db_path = args.db or settings.db_path
    prepare_database(db_path)
    engine = make_engine(db_path)
    try:
        with session_scope(make_session_factory(engine)) as session:
            report = ObservationService(SqlObservationStore(session)).rebuild()
    finally:
        engine.dispose()
    created, closed = len(report.opened), len(report.closed)
    print(f"База даних: {db_path}")
    print(f"Спостережень створено: {created}")
    print(f"З них закрито: {closed}")
    print(f"Відкритих зараз: {created - closed}")


def report(args: argparse.Namespace, settings: Settings) -> None:
    db_path = args.db or settings.db_path
    fuel = normalize_fuel(args.fuel) or args.fuel.strip().upper()
    year = args.year or datetime.now(UTC).year
    prepare_database(db_path)
    engine = make_engine(db_path)
    try:
        with session_scope(make_session_factory(engine)) as session:
            lines = build_report(SqlPriceQueries(session), fuel, year)
    finally:
        engine.dispose()
    if not lines:
        raise StorageError(f"немає цін на {fuel}")
    if args.csv:
        with args.csv.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(asdict(lines[0])), delimiter=";")
            writer.writeheader()
            writer.writerows(asdict(line) for line in lines)
        print(f"Звіт записано: {args.csv}")
        return
    print(f"{fuel}: ціни за областями, грн/л; перевищення за {year} рік")
    print(f"{'Область':<18}{'серед.':>8}{'мін.':>8}{'макс.':>8}{'замірів':>9}{'діб':>5}")
    for x in lines:
        print(
            f"{x.region:<18}{x.avg_uah:>8.2f}{x.min_uah:>8.2f}{x.max_uah:>8.2f}"
            f"{x.measurements:>9}{x.exceedance_days:>5}"
        )


def backup_db(args: argparse.Namespace, settings: Settings) -> None:
    count = backup(args.db or settings.db_path, args.file)
    print(f"Копію збережено й перевірено: {args.file} (цін: {count})")


def restore_db(args: argparse.Namespace, settings: Settings) -> None:
    db_path = args.db or settings.db_path
    count = restore(args.file, db_path)
    print(f"Базу відновлено: {db_path} (цін: {count})")


def create_user(args: argparse.Namespace, settings: Settings) -> None:
    db_path = args.db or settings.db_path
    prepare_database(db_path)
    token = new_token()
    engine = make_engine(db_path)
    try:
        with session_scope(make_session_factory(engine)) as session:
            user = SqlAccounts(session).create_user(
                args.name, hash_token(token), "admin" if args.admin else "user"
            )
    finally:
        engine.dispose()
    print(f"Користувача створено: {user.name} (id {user.id}, роль {user.role})")
    print(f"Токен (показується один раз, збережіть його): {token}")


def serve(args: argparse.Namespace, settings: Settings) -> None:
    import uvicorn  # імпорт тут, щоб решта команд не чекала на завантаження веб-стеку

    if args.db:
        os.environ["DB_PATH"] = str(args.db)  # успадкує й процес перезапуску (--reload)
    logger.info("API: http://%s:%d/docs", args.host, args.port)
    uvicorn.run(
        "fuelradar.api.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_config=None,  # записи uvicorn ідуть у спільний JSON-журнал
        access_log=False,  # запити журналює RequestIdMiddleware
    )


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings()
        setup(args.log_level or settings.log_level)
        if args.command == "collect":
            collect(args, settings)
        elif args.command == "init-db":
            init_db(args, settings)
        elif args.command == "seed":
            seed(args, settings)
        elif args.command == "rebuild-observations":
            rebuild_observations(args, settings)
        elif args.command == "report":
            report(args, settings)
        elif args.command == "backup":
            backup_db(args, settings)
        elif args.command == "restore":
            restore_db(args, settings)
        elif args.command == "create-user":
            create_user(args, settings)
        elif args.command == "serve":
            serve(args, settings)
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
