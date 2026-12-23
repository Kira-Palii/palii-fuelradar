"""Чисті функції нормалізації: пальне, ціна, час. Нічого не читають і не друкують."""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MIN_PRICE_KOP = 1_000  # 10 грн/л: нижче вважаємо сміттям
MAX_PRICE_KOP = 20_000  # 200 грн/л: вище вважаємо сміттям

_UAH_UNITS = frozenset({"грн", "грн/л", "uah", "uah/l"})
_KOP_UNITS = frozenset({"коп", "коп/л", "kop", "kop/l"})

# Кириличні літери, схожі на латинські: «А-95» може бути записано обома способами.
_CYR_TO_LAT = str.maketrans(
    {
        "А": "A",
        "В": "B",
        "Е": "E",
        "І": "I",
        "К": "K",
        "М": "M",
        "Н": "H",
        "О": "O",
        "Р": "P",
        "С": "C",
        "Т": "T",
        "Х": "X",
    }
)

_RAW_FUEL_ALIASES = {
    "A95": "A95",
    "95": "A95",
    "A92": "A92",
    "92": "A92",
    "ДП": "DP",
    "ДТ": "DP",
    "DP": "DP",
    "DIESEL": "DP",
    "ГАЗ": "LPG",
    "LPG": "LPG",
}
# Ключі проходять ту саму заміну літер, що й вхід, інакше «ГАЗ» не знайдеться.
_FUEL_ALIASES = {key.translate(_CYR_TO_LAT): code for key, code in _RAW_FUEL_ALIASES.items()}


def normalize_fuel(raw: str) -> str | None:
    """Повертає канонічний код пального (A95, A92, DP, LPG) або None, якщо невідоме."""
    key = "".join(ch for ch in raw.upper() if ch not in " -._").translate(_CYR_TO_LAT)
    return _FUEL_ALIASES.get(key)


def parse_price_kop(raw: object, unit: str = "грн") -> int:
    """Перетворює ціну в цілі копійки за літр. Кидає ValueError, якщо ціна некоректна."""
    if raw is None or isinstance(raw, bool):
        raise ValueError("price is missing")
    text = str(raw).strip().replace(",", ".")
    if not text:
        raise ValueError("price is empty")
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"price is not a number: {raw!r}") from None
    if not value.is_finite():
        raise ValueError(f"price is not finite: {raw!r}")

    unit_key = unit.strip().lower()
    if unit_key in _UAH_UNITS:
        value *= 100
    elif unit_key not in _KOP_UNITS:
        raise ValueError(f"unknown price unit: {unit!r}")

    kop = int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    if not MIN_PRICE_KOP <= kop <= MAX_PRICE_KOP:
        raise ValueError(f"price out of range: {kop} kop")
    return kop


def to_naive_utc(moment: datetime) -> datetime:
    """Приводить час до UTC без позначки пояса; наївний час вважається вже UTC."""
    if moment.tzinfo is None:
        return moment
    return moment.astimezone(UTC).replace(tzinfo=None)
