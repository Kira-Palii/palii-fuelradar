"""Підставний API цін на пальне: розробка й демонстрація без доступу до чужого сервісу.

    python scripts/fake_api.py --port 8099
    python scripts/fake_api.py --csv data/prices.csv    # записати CSV і вийти

Дані детерміновані (параметр --seed) і навмисно «брудні»: різні одиниці, кома замість
крапки, різні написання пального, час із поясом, дублікати та биті записи.
"""

import argparse
import csv
import json
import threading
import time
from datetime import UTC, date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from random import Random
from typing import Any
from urllib.parse import parse_qs, urlparse

REGIONS = [
    "Одеська",
    "Київська",
    "Львівська",
    "Харківська",
    "Дніпропетровська",
    "Запорізька",
    "Вінницька",
    "Полтавська",
]
BRANDS = ["OKKO", "WOG", "SOCAR", "UPG", "Shell", "БРСМ"]
STREETS = ["Шевченка", "Соборна", "Гагаріна", "Зелена", "Київська", "Лесі Українки", "Миру"]
# код пального -> (варіанти запису, базова ціна в копійках)
FUELS: dict[str, tuple[list[str], int]] = {
    "A95": (["А-95", "A-95", "95"], 5450),
    "A92": (["А-92", "A-92", "92"], 5150),
    "DP": (["ДП", "diesel"], 5600),
    "LPG": (["Газ", "LPG"], 3100),
}
FIELDS = ["station_code", "brand", "address", "region", "fuel", "price", "unit", "ts"]
SPIKE_CHANCE = 0.08  # частка пар «АЗС + пальне» з періодом стрибка ціни
BAD_CHANCE = 0.012  # частка биттих записів
DUPLICATE_CHANCE = 0.005  # частка записів, що повторюються


def pick[T](rng: Random, items: list[T]) -> T:
    return items[int(rng.random() * len(items))]


def number(rng: Random, low: int, high: int) -> int:
    """Ціле від low до high включно. Лише random(): результат однаковий у всіх версіях Python."""
    return low + int(rng.random() * (high - low + 1))


def build_stations(rng: Random, per_region: int) -> list[dict[str, str]]:
    stations = []
    for region_no, region in enumerate(REGIONS, start=1):
        for n in range(1, per_region + 1):
            street = pick(rng, STREETS)
            stations.append(
                {
                    "code": f"UA-{region_no:02d}-{n:03d}",
                    "brand": pick(rng, BRANDS),
                    "region": region,
                    "address": f"вул. {street}, {number(rng, 1, 150)}",
                }
            )
    return stations


def corrupt(rng: Random, row: dict[str, Any], kop: int) -> None:
    """Псує запис одним із шести способів."""
    kind = number(rng, 0, 5)
    if kind == 0:
        row["price"] = ""
    elif kind == 1:
        row["price"] = "н/д"
    elif kind == 2:
        row["price"], row["unit"] = kop, "грн"  # копійки, підписані як гривні
    elif kind == 3:
        row["fuel"] = "A-100"
    elif kind == 4:
        row["station_code"] = ""
    else:
        row["ts"] = "вчора"


def build_rows(seed: int, start: date, days: int, per_region: int) -> list[dict[str, Any]]:
    """Одне вимірювання на добу для кожної пари «АЗС + пальне». Рядки йдуть за часом."""
    rng = Random(seed)
    factor = {region: 0.98 + 0.05 * rng.random() for region in REGIONS}
    stations = build_stations(rng, per_region)

    # Періоди стрибка: (перший день, тривалість, множник). Після кожного лишається ≥ 3 доби норми.
    spikes: dict[tuple[str, str], tuple[int, int, float]] = {}
    if days >= 12:
        for station in stations:
            for fuel in FUELS:
                if rng.random() < SPIKE_CHANCE:
                    length = number(rng, 3, 6)
                    first = number(rng, 2, days - length - 3)
                    spikes[(station["code"], fuel)] = (first, length, 1.12 + 0.06 * rng.random())

    local_zone = timezone(timedelta(hours=2))
    rows: list[dict[str, Any]] = []
    for day in range(days):
        for station in stations:
            for fuel, (names, base) in FUELS.items():
                value = base * factor[station["region"]] * (0.985 + 0.03 * rng.random())
                spike = spikes.get((station["code"], fuel))
                if spike and spike[0] <= day < spike[0] + spike[1]:
                    value *= spike[2]
                kop = round(value)

                instant = datetime.combine(start, datetime.min.time(), tzinfo=UTC) + timedelta(
                    days=day, hours=6, minutes=number(rng, 0, 59)
                )
                if rng.random() < 0.1:
                    stamp = instant.astimezone(local_zone).isoformat(timespec="seconds")
                else:
                    stamp = instant.replace(tzinfo=None).isoformat(timespec="seconds")

                shape = rng.random()
                price: Any
                if shape < 0.70:
                    price, unit = round(kop / 100, 2), "грн"
                elif shape < 0.85:
                    price, unit = f"{kop / 100:.2f}".replace(".", ","), "грн"
                else:
                    price, unit = kop, "коп"

                row: dict[str, Any] = {
                    "station_code": station["code"],
                    "brand": station["brand"],
                    "address": station["address"],
                    "region": station["region"],
                    "fuel": pick(rng, names),
                    "price": price,
                    "unit": unit,
                    "ts": stamp,
                }
                if rng.random() < BAD_CHANCE:
                    corrupt(rng, row, kop)
                rows.append(row)
                if rng.random() < DUPLICATE_CHANCE:
                    rows.append(dict(row))
    return rows


def write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)


class ApiServer(ThreadingHTTPServer):
    request_queue_size = 128  # типових 5 з'єднань не вистачає для дослідів із паралельністю
    daemon_threads = True

    def __init__(
        self, address: tuple[str, int], rows: list[dict[str, Any]], latency: float, token: str
    ) -> None:
        super().__init__(address, Handler)
        self.rows = rows
        self.latency = latency
        self.token = token
        self.counts: dict[str, int] = {}
        self.lock = threading.Lock()

    def hit(self, path: str) -> int:
        with self.lock:
            self.counts[path] = self.counts.get(path, 0) + 1
            return self.counts[path]

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {"requests": sum(self.counts.values()), "routes": dict(self.counts)}

    def reset(self) -> None:
        with self.lock:
            self.counts.clear()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep-alive: клієнт перевикористовує з'єднання

    @property
    def api(self) -> ApiServer:
        assert isinstance(self.server, ApiServer)
        return self.server

    def log_message(self, format: str, *args: Any) -> None:
        """Тиша в консолі: підставний сервер не має засмічувати вивід."""

    def send_body(
        self, body: bytes, content_type: str, status: int, headers: dict[str, str] | None = None
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def send_json(
        self, payload: Any, status: int = 200, headers: dict[str, str] | None = None
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_body(body, "application/json; charset=utf-8", status, headers)

    def do_GET(self) -> None:
        url = urlparse(self.path)
        query = parse_qs(url.query)
        api = self.api
        hits = api.hit(url.path)
        if api.latency:
            time.sleep(api.latency)
        match url.path:
            case "/health":
                self.send_json({"status": "ok"})
            case "/stats":
                self.send_json(api.snapshot())
            case "/reset":
                api.reset()
                self.send_json({"status": "reset"})
            case "/prices":
                self.prices(query)
            case "/flaky":  # 500, 500, далі 200
                if hits <= 2:
                    self.send_json({"detail": "temporary failure"}, 500)
                else:
                    self.send_json({"status": "ok"})
            case "/throttled":  # 429 з Retry-After: 1, далі 200
                if hits == 1:
                    self.send_json({"detail": "too many requests"}, 429, {"Retry-After": "1"})
                else:
                    self.send_json({"status": "ok"})
            case "/broken":  # 200, але тіло не є JSON
                self.send_body("це не JSON".encode(), "text/plain; charset=utf-8", 200)
            case _:
                self.send_json({"detail": "not found"}, 404)

    def prices(self, query: dict[str, list[str]]) -> None:
        api = self.api
        if api.token and self.headers.get("Authorization") != f"Bearer {api.token}":
            self.send_json({"detail": "unauthorized"}, 401)
            return
        try:
            page = int(query.get("page", ["1"])[0])
            per_page = int(query.get("per_page", ["100"])[0])
        except ValueError:
            self.send_json({"detail": "page and per_page must be integers"}, 400)
            return
        if page < 1 or not 1 <= per_page <= 1000:
            self.send_json({"detail": "page must be >= 1, per_page in 1..1000"}, 400)
            return
        offset = (page - 1) * per_page
        self.send_json(
            {
                "total": len(api.rows),
                "page": page,
                "per_page": per_page,
                "items": api.rows[offset : offset + per_page],
            }
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Підставний API цін на пальне")
    parser.add_argument("--host", default="127.0.0.1", help="0.0.0.0 — для контейнера")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--days", type=int, default=30, help="скільки діб даних")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 11, 1))
    parser.add_argument("--stations", type=int, default=10, help="АЗС на область")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--latency", type=float, default=0.0, help="затримка відповіді, с")
    parser.add_argument("--token", default="", help="вимагати Authorization: Bearer <token>")
    parser.add_argument("--csv", type=Path, help="записати дані в CSV і вийти")
    args = parser.parse_args()

    rows = build_rows(args.seed, args.start, args.days, args.stations)
    if args.csv:
        write_csv(rows, args.csv)
        print(f"Записано {len(rows)} рядків у {args.csv}")
        return

    server = ApiServer((args.host, args.port), rows, args.latency, args.token)
    print(f"Підставний API слухає http://{args.host}:{args.port}")
    print(f"Записів у наборі: {len(rows)}")
    print(f"Затримка відповіді: {args.latency * 1000:.0f} мс")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nЗупинено")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
