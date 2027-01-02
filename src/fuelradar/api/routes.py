"""Маршрути API: ресурси названо іменниками, дію задає метод HTTP, а коди станів — частина контракту."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Response, status

from ..domain.models import PricePoint
from ..domain.parsing import normalize_fuel, to_naive_utc
from ..security import hash_token, new_token
from .deps import Accounts, AdminUser, Catalog, CurrentUser, Queries, Recorder
from .problems import documented
from .schemas import (
    ComparisonOut,
    CurrentPriceOut,
    ExceedanceOut,
    FuelTypeCreate,
    FuelTypeOut,
    FuelTypeUpdate,
    NotificationOut,
    ObservationOut,
    Page,
    PeriodOut,
    PriceCreate,
    PriceHistoryOut,
    PriceRecordedOut,
    RegisteredOut,
    SeasonOut,
    StationCreate,
    StationOut,
    StationUpdate,
    SubscriptionCreate,
    SubscriptionOut,
    UserCreate,
    UserOut,
)

MAX_PAGE_SIZE = 100  # захист від запитів «віддай усе»
MAX_PERIODS = 366  # найбільше періодів в одній відповіді з історією цін

PageNumber = Annotated[int, Query(ge=1, description="номер сторінки, з 1")]
PageSize = Annotated[
    int, Query(ge=1, le=MAX_PAGE_SIZE, description=f"розмір сторінки, не більше {MAX_PAGE_SIZE}")
]
Region = Annotated[str | None, Query(description="точна назва області, наприклад «Одеська»")]
FuelFilter = Annotated[str | None, Query(description="вид пального: A95, A92, DP, LPG")]
FuelRequired = Annotated[str, Query(min_length=1, description="вид пального: A95, A92, DP, LPG")]

system = APIRouter(tags=["system"])
public = APIRouter(prefix="/api/v1", tags=["public"], responses=documented(404))
account = APIRouter(prefix="/api/v1", tags=["user"], responses=documented(401, 404, 409))
admin = APIRouter(prefix="/api/v1", tags=["admin"], responses=documented(401, 403, 404, 409))


def fuel_code(raw: str) -> str:
    """«А-95», «a95» і «95» означають те саме; невідомі коди (їх додає адміністратор) — як є."""
    return normalize_fuel(raw) or raw.strip().upper()


def optional_fuel(raw: str | None) -> str | None:
    return fuel_code(raw) if raw else None


def optional_text(raw: str | None) -> str | None:
    return raw or None


@system.get("/healthz")
@system.get("/health", include_in_schema=False)
def health(queries: Queries) -> dict[str, object]:
    """Сервіс живий, база відповідає; повертає кількість збережених цін."""
    return {"status": "ok", "prices": queries.count_prices()}


@public.get("/stations", response_model=Page[StationOut])
def list_stations(
    queries: Queries,
    region: Region = None,
    fuel_type: FuelFilter = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> Page[StationOut]:
    """Перелік АЗС із фільтрами за областю й видом пального (є хоч одна ціна цього пального)."""
    region, fuel = optional_text(region), optional_fuel(fuel_type)
    records = queries.list_stations(region, fuel, page_size, (page - 1) * page_size)
    return Page(
        items=[StationOut.of(record) for record in records],
        total=queries.count_stations(region, fuel),
        page=page,
        page_size=page_size,
    )


@public.get("/stations/{station_id}", response_model=StationOut)
def get_station(station_id: int, queries: Queries) -> StationOut:
    """Одна АЗС за ідентифікатором."""
    station = queries.get_station(station_id)
    if station is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"АЗС {station_id} не існує")
    return StationOut.of(station)


@public.get("/stations/{station_id}/prices", response_model=PriceHistoryOut)
def station_prices(
    station_id: int,
    queries: Queries,
    fuel_type: FuelRequired,
    date_from: Annotated[date | None, Query(alias="from", description="з дати, включно")] = None,
    date_to: Annotated[date | None, Query(alias="to", description="до дати, включно")] = None,
    agg: Annotated[
        Literal["day", "month"], Query(description="агрегація: за добу або за місяць")
    ] = "day",
) -> PriceHistoryOut:
    """Історія цін однієї АЗС за період: середня, найменша й найбільша ціна по добах або місяцях."""
    station = queries.get_station(station_id)
    if station is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"АЗС {station_id} не існує")
    code = fuel_code(fuel_type)
    if queries.get_fuel_type(code) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"вид пального {fuel_type} не існує")
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(422, "from не може бути пізніше за to")
    start = datetime.combine(date_from, time.min) if date_from else None
    end = datetime.combine(date_to + timedelta(days=1), time.min) if date_to else None
    periods = queries.price_history(station_id, code, start, end, agg, MAX_PERIODS + 1)
    if len(periods) > MAX_PERIODS:
        raise HTTPException(
            422,
            f"період завеликий: понад {MAX_PERIODS} інтервалів, вкажіть from і to",
        )
    return PriceHistoryOut(
        station=StationOut.of(station),
        fuel_type=code,
        agg=agg,
        items=[PeriodOut.of(period) for period in periods],
    )


@public.get("/prices/current", response_model=Page[CurrentPriceOut])
def current_prices(
    queries: Queries,
    region: Region = None,
    fuel_type: FuelFilter = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> Page[CurrentPriceOut]:
    """Поточні (останні відомі) ціни для кожної пари «АЗС + пальне»."""
    region, fuel = optional_text(region), optional_fuel(fuel_type)
    records = queries.current_prices(region, fuel, page_size, (page - 1) * page_size)
    return Page(
        items=[CurrentPriceOut.of(record) for record in records],
        total=queries.count_current_prices(region, fuel),
        page=page,
        page_size=page_size,
    )


@public.get("/fuel-types", response_model=list[FuelTypeOut])
def list_fuel_types(queries: Queries) -> list[FuelTypeOut]:
    """Довідник видів пального з пороговими цінами (нормою)."""
    return [FuelTypeOut.of(record) for record in queries.list_fuel_types()]


@public.get("/fuel-types/{code}", response_model=FuelTypeOut)
def get_fuel_type(code: str, queries: Queries) -> FuelTypeOut:
    """Один вид пального за кодом."""
    record = queries.get_fuel_type(fuel_code(code))
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"вид пального {code} не існує")
    return FuelTypeOut.of(record)


@public.get("/stats/exceedances", response_model=list[ExceedanceOut])
def exceedance_days(
    queries: Queries,
    year: Annotated[int, Query(ge=2000, le=2100, description="рік")],
    region: Region = None,
    fuel_type: FuelFilter = None,
    station_id: Annotated[int | None, Query(ge=1)] = None,
) -> list[ExceedanceOut]:
    """Скільки діб за рік ціна перевищувала норму, за областями й видами пального."""
    records = queries.exceedance_days(
        year, optional_text(region), optional_fuel(fuel_type), station_id
    )
    return [ExceedanceOut.of(record) for record in records]


@public.get("/stats/seasonal", response_model=list[SeasonOut])
def seasonal(queries: Queries, fuel_type: FuelRequired, region: Region = None) -> list[SeasonOut]:
    """Сезонна динаміка: середня ціна за календарними місяцями (1–12) за всі роки."""
    records = queries.seasonal(fuel_code(fuel_type), optional_text(region))
    return [SeasonOut.of(record) for record in records]


@public.get("/stats/compare", response_model=list[ComparisonOut])
def compare(
    queries: Queries,
    fuel_type: FuelRequired,
    by: Annotated[Literal["region", "station"], Query(description="що порівнювати")] = "region",
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
) -> list[ComparisonOut]:
    """Порівняння областей або окремих АЗС за середньою ціною (від найдорожчих)."""
    return [ComparisonOut.of(r) for r in queries.compare(by, fuel_code(fuel_type), limit)]


@public.post("/users", response_model=RegisteredOut, status_code=status.HTTP_201_CREATED)
def register(body: UserCreate, accounts: Accounts) -> RegisteredOut:
    """Зареєструватися й отримати токен. Роль завжди user: адміністратором так не стати."""
    token = new_token()
    user = accounts.create_user(body.name, hash_token(token), "user")
    return RegisteredOut(id=user.id, name=user.name, role=user.role, token=token)


@account.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    """Хто я: ім'я й роль за токеном."""
    return UserOut.of(user)


@account.get("/observations", response_model=Page[ObservationOut])
def list_observations(
    queries: Queries,
    user: CurrentUser,
    status_: Annotated[Literal["open", "closed"] | None, Query(alias="status")] = None,
    station_id: Annotated[int | None, Query(ge=1)] = None,
    fuel_type: FuelFilter = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> Page[ObservationOut]:
    """Журнал спостережень цінових аномалій зі станами й тривалістю (найновіші першими)."""
    fuel = optional_fuel(fuel_type)
    records = queries.list_observations(
        status_, station_id, fuel, page_size, (page - 1) * page_size
    )
    return Page(
        items=[ObservationOut.of(record) for record in records],
        total=queries.count_observations(status_, station_id, fuel),
        page=page,
        page_size=page_size,
    )


@account.post("/subscriptions", response_model=SubscriptionOut, status_code=status.HTTP_201_CREATED)
def subscribe(
    body: SubscriptionCreate, user: CurrentUser, queries: Queries, accounts: Accounts
) -> SubscriptionOut:
    """Підписатися на сповіщення про відкриття спостережень на АЗС."""
    if queries.get_station(body.station_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"АЗС {body.station_id} не існує")
    record = accounts.add_subscription(user.id, body.station_id)
    if record is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "підписка на цю АЗС уже існує")
    return SubscriptionOut.of(record)


@account.get("/subscriptions", response_model=list[SubscriptionOut])
def list_subscriptions(user: CurrentUser, accounts: Accounts) -> list[SubscriptionOut]:
    """Мої підписки."""
    return [SubscriptionOut.of(record) for record in accounts.list_subscriptions(user.id)]


@account.delete("/subscriptions/{subscription_id}", status_code=status.HTTP_204_NO_CONTENT)
def unsubscribe(subscription_id: int, user: CurrentUser, accounts: Accounts) -> None:
    """Скасувати свою підписку."""
    if not accounts.delete_subscription(user.id, subscription_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"підписки {subscription_id} не існує")


@account.get("/notifications", response_model=Page[NotificationOut])
def list_notifications(
    user: CurrentUser, accounts: Accounts, page: PageNumber = 1, page_size: PageSize = 20
) -> Page[NotificationOut]:
    """Мої сповіщення про відкриті спостереження (найновіші першими)."""
    records = accounts.list_notifications(user.id, page_size, (page - 1) * page_size)
    return Page(
        items=[NotificationOut.of(record) for record in records],
        total=accounts.count_notifications(user.id),
        page=page,
        page_size=page_size,
    )


@admin.post("/prices", response_model=PriceRecordedOut, status_code=status.HTTP_201_CREATED)
def record_price(
    body: PriceCreate, admin_: AdminUser, queries: Queries, recorder: Recorder, response: Response
) -> PriceRecordedOut:
    """Додати ціну вручну (лише адміністратор): доповнює автоматичний збір.

    Ціна, спостереження й сповіщення підписникам записуються однією транзакцією. Повторне
    надсилання того самого вимірювання дубля не створює й повертає 200.
    """
    station = queries.get_station(body.station_id)
    if station is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"АЗС {body.station_id} не існує")
    code = fuel_code(body.fuel_type)
    if queries.get_fuel_type(code) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"вид пального {body.fuel_type} не існує")
    point = PricePoint(
        station_code=station.code,
        brand=station.brand,
        address=station.address,
        region=station.region,
        fuel_code=code,
        price_kop=body.price_kop,
        collected_at=to_naive_utc(body.collected_at or datetime.now(UTC)),
    )
    created, report = recorder.record(point)
    if not created:
        response.status_code = status.HTTP_200_OK
    return PriceRecordedOut(
        created=created,
        observations_opened=len(report.opened),
        observations_closed=len(report.closed),
    )


@admin.post("/fuel-types", response_model=FuelTypeOut, status_code=status.HTTP_201_CREATED)
def create_fuel_type(body: FuelTypeCreate, admin_: AdminUser, accounts: Accounts) -> FuelTypeOut:
    """Додати вид пального з пороговою ціною (лише адміністратор)."""
    record = accounts.create_fuel_type(body.code, body.name, body.threshold_kop)
    if record is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"вид пального {body.code} уже існує")
    return FuelTypeOut.of(record)


@admin.put("/fuel-types/{code}", response_model=FuelTypeOut)
def update_fuel_type(
    code: str, body: FuelTypeUpdate, admin_: AdminUser, accounts: Accounts
) -> FuelTypeOut:
    """Змінити назву або порогову ціну (лише адміністратор).

    Уже створені спостереження не змінюються: для перерахунку є команда rebuild-observations.
    """
    record = accounts.update_fuel_type(fuel_code(code), body.name, body.threshold_kop)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"вид пального {code} не існує")
    return FuelTypeOut.of(record)


@admin.delete("/fuel-types/{code}", status_code=status.HTTP_204_NO_CONTENT)
def delete_fuel_type(code: str, admin_: AdminUser, catalog: Catalog) -> None:
    """Видалити вид пального, для якого ще немає цін (лише адміністратор)."""
    check_deleted(catalog.delete_fuel_type(fuel_code(code)), f"вид пального {code}")


@admin.post("/stations", response_model=StationOut, status_code=status.HTTP_201_CREATED)
def create_station(body: StationCreate, admin_: AdminUser, catalog: Catalog) -> StationOut:
    """Додати АЗС (лише адміністратор)."""
    record = catalog.create_station(body.code, body.brand, body.address, body.region)
    if record is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"АЗС {body.code} уже існує")
    return StationOut.of(record)


@admin.put("/stations/{station_id}", response_model=StationOut)
def update_station(
    station_id: int, body: StationUpdate, admin_: AdminUser, catalog: Catalog
) -> StationOut:
    """Змінити мережу, адресу або область АЗС (лише адміністратор)."""
    record = catalog.update_station(station_id, body.brand, body.address, body.region)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"АЗС {station_id} не існує")
    return StationOut.of(record)


@admin.delete("/stations/{station_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_station(station_id: int, admin_: AdminUser, catalog: Catalog) -> None:
    """Видалити АЗС без цін і підписок (лише адміністратор)."""
    check_deleted(catalog.delete_station(station_id), f"АЗС {station_id}")


def check_deleted(result: Literal["deleted", "missing", "in_use"], what: str) -> None:
    if result == "missing":
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{what} не існує")
    if result == "in_use":
        raise HTTPException(status.HTTP_409_CONFLICT, f"{what}: є пов'язані записи")
