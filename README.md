# FuelRadar

Моніторинг цін на пальне за регіонами: збір, історія, виявлення цінових стрибків і сповіщення.

**Робоча версія:** <https://palii-fuelradar.onrender.com/docs>
(безкоштовний сервіс засинає без запитів, тому перше відкриття може тривати до хвилини)

## Що робить сервіс

1. Збирає ціни з CSV або HTTP-API, приводить їх до гривень за літр і відкидає некоректні записи.
2. Для кожної пари «АЗС + пальне» відкриває спостереження, коли ціна перевищує поріг, і закриває
   його після двох вимірювань у нормі.
3. Сповіщає підписників АЗС і віддає історію та аналітику через REST API.

> **Дані навчальні.** Їх створює `scripts/fake_api.py`: імітація зовнішнього API з різними
> одиницями, дублікатами й битими записами. Це не реальні ціни мереж АЗС.

## Стек

Python 3.12, FastAPI, Pydantic, SQLAlchemy 2.0, Alembic, SQLite, httpx, Docker, GitHub Actions.

## Запуск

Docker, увесь стек однією командою (API, підставне джерело, збір щогодини):

```bash
docker compose up --build
```

Без Docker:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
fuelradar seed                   # база з нуля: міграції, довідник, понад 1700 цін
fuelradar serve                  # http://127.0.0.1:8000/docs
```

Налаштування описано в `.env.example`; скопіюйте його в `.env`. Файл `.env` у репозиторій не потрапляє.

## Команди

| Команда | Призначення |
|---|---|
| `fuelradar seed` | створити базу й наповнити її навчальним набором |
| `fuelradar collect FILE.csv` | зібрати ціни з файлу |
| `fuelradar collect --api-url URL --concurrency 5 --every 3600` | збір з API щогодини |
| `fuelradar report --fuel A95 --year 2026 [--csv FILE]` | звіт за областями |
| `fuelradar rebuild-observations` | перерахувати спостереження за історією |
| `fuelradar create-user NAME [--admin]` | створити користувача |
| `fuelradar backup FILE` / `fuelradar restore FILE` | резервна копія й відновлення |
| `fuelradar serve` | запустити API |

Перед `restore` зупиніть API та збір.

## Ключовий сценарій через API

1. `POST /api/v1/users` — реєстрація, у відповіді токен.
2. `POST /api/v1/subscriptions` — підписка на АЗС.
3. `POST /api/v1/prices` (адміністратор) — ціна вище за поріг відкриває спостереження.
4. `GET /api/v1/notifications` — сповіщення підписника.

Токен адміністратора задає змінна `ADMIN_TOKEN` (щонайменше 16 символів).

## Архітектура

```
api, cli  →  services  →  domain
   ↓            ↑ протоколи
sources, storage
```

Напрям залежностей перевіряє `import-linter`. Рішення описано в [docs/adr](docs/adr).

## Перевірки

```bash
ruff check . && ruff format --check .
mypy src
lint-imports
pytest --cov=fuelradar
python scripts/measure_pipeline.py                       # пам'ять, асинхронність, швидкість
python scripts/measure_storage.py --db data/fuelradar.db # індекси й транзакції
```
