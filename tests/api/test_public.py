from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from tests.api.conftest import T0, ingest, row

pytestmark = pytest.mark.usefixtures("seeded")


def test_health_reports_the_number_of_prices(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "prices": 12}


def test_stations_page_has_total_and_shape(client: TestClient) -> None:
    body = client.get("/api/v1/stations").json()

    assert (body["total"], body["page"], body["page_size"]) == (3, 1, 20)
    assert [s["code"] for s in body["items"]] == ["S1", "S2", "S3"]
    assert set(body["items"][0]) == {"id", "code", "brand", "address", "region"}


def test_stations_filter_by_region(client: TestClient) -> None:
    body = client.get("/api/v1/stations", params={"region": "Київська"}).json()

    assert body["total"] == 2
    assert [s["code"] for s in body["items"]] == ["S2", "S3"]


@pytest.mark.parametrize("fuel", ["LPG", "lpg", "Газ"])
def test_stations_filter_by_fuel_accepts_spellings(client: TestClient, fuel: str) -> None:
    body = client.get("/api/v1/stations", params={"fuel_type": fuel}).json()

    assert [s["code"] for s in body["items"]] == ["S3"]


def test_cyrillic_a95_means_a95(client: TestClient) -> None:
    body = client.get("/api/v1/stations", params={"fuel_type": "А-95"}).json()

    assert [s["code"] for s in body["items"]] == ["S1", "S2"]


def test_filters_combine(client: TestClient) -> None:
    body = client.get("/api/v1/stations", params={"region": "Київська", "fuel_type": "A95"}).json()

    assert [s["code"] for s in body["items"]] == ["S2"]
    assert body["total"] == 1


def test_unknown_region_gives_empty_page(client: TestClient) -> None:
    body = client.get("/api/v1/stations", params={"region": "Нікопольська"}).json()

    assert (body["items"], body["total"]) == ([], 0)


def test_page_size_cuts_the_page_but_not_the_total(client: TestClient) -> None:
    first = client.get("/api/v1/stations", params={"page_size": 2}).json()
    second = client.get("/api/v1/stations", params={"page_size": 2, "page": 2}).json()

    assert (first["total"], second["total"]) == (3, 3)
    assert [s["code"] for s in first["items"]] == ["S1", "S2"]
    assert [s["code"] for s in second["items"]] == ["S3"]


@pytest.mark.parametrize(
    "params, field",
    [
        ({"page_size": 0}, "page_size"),
        ({"page_size": 101}, "page_size"),
        ({"page": 0}, "page"),
        ({"page": "abc"}, "page"),
    ],
)
def test_bad_paging_is_422_with_the_right_location(
    client: TestClient, params: dict[str, object], field: str
) -> None:
    response = client.get("/api/v1/stations", params=params)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", field]


def test_prices_by_day(client: TestClient) -> None:
    body = client.get("/api/v1/stations/1/prices", params={"fuel_type": "A95"}).json()

    assert body["station"]["code"] == "S1"
    assert (body["fuel_type"], body["agg"]) == ("A95", "day")
    assert [p["period"] for p in body["items"]][:2] == ["2026-11-10", "2026-11-11"]
    assert len(body["items"]) == 6
    assert body["items"][1] == {
        "period": "2026-11-11",
        "avg_uah": 59.0,
        "min_uah": 59.0,
        "max_uah": 59.0,
        "measurements": 1,
    }


def test_prices_by_month_are_aggregated_in_sql(client: TestClient) -> None:
    """Критерій 4: агрегація по місяцях виконується запитом до бази."""
    body = client.get(
        "/api/v1/stations/1/prices", params={"fuel_type": "A95", "agg": "month"}
    ).json()

    assert body["items"] == [
        {
            "period": "2026-11",
            "avg_uah": 57.25,
            "min_uah": 54.0,
            "max_uah": 61.0,
            "measurements": 6,
        }
    ]


def test_period_bounds_are_inclusive(client: TestClient) -> None:
    body = client.get(
        "/api/v1/stations/1/prices",
        params={"fuel_type": "A95", "from": "2026-11-11", "to": "2026-11-12"},
    ).json()

    assert [p["period"] for p in body["items"]] == ["2026-11-11", "2026-11-12"]


def test_period_without_data_is_empty(client: TestClient) -> None:
    body = client.get(
        "/api/v1/stations/1/prices", params={"fuel_type": "A95", "from": "2027-01-01"}
    ).json()

    assert body["items"] == []


def test_unknown_station_is_404(client: TestClient) -> None:
    response = client.get("/api/v1/stations/999/prices", params={"fuel_type": "A95"})

    assert response.status_code == 404
    assert "999" in response.json()["detail"]


def test_unknown_fuel_is_404(client: TestClient) -> None:
    response = client.get("/api/v1/stations/1/prices", params={"fuel_type": "XYZ"})

    assert response.status_code == 404
    assert "Traceback" not in response.text


def test_station_id_must_be_a_number(client: TestClient) -> None:
    response = client.get("/api/v1/stations/abc/prices", params={"fuel_type": "A95"})

    assert response.status_code == 422


@pytest.mark.parametrize(
    "params",
    [
        {"fuel_type": "A95", "from": "2026-11-12", "to": "2026-11-11"},
        {"fuel_type": "A95", "agg": "week"},
        {"fuel_type": "A95", "from": "вчора"},
        {},
    ],
)
def test_bad_history_parameters_are_422(client: TestClient, params: dict[str, str]) -> None:
    assert client.get("/api/v1/stations/1/prices", params=params).status_code == 422


def test_too_many_periods_are_refused(client: TestClient, factory: sessionmaker[Session]) -> None:
    long_history = [row("S1", "DP", "56,00", day) for day in range(2, 402)]
    ingest(factory, long_history)

    by_day = client.get("/api/v1/stations/1/prices", params={"fuel_type": "DP"})
    by_month = client.get("/api/v1/stations/1/prices", params={"fuel_type": "DP", "agg": "month"})
    narrow = client.get(
        "/api/v1/stations/1/prices",
        params={"fuel_type": "DP", "from": "2026-11-10", "to": "2026-12-10"},
    )

    assert by_day.status_code == 422
    assert "період завеликий" in by_day.json()["detail"]
    assert by_month.status_code == 200
    assert narrow.status_code == 200
    assert len(narrow.json()["items"]) == 31


def test_current_prices_are_the_latest_per_station_and_fuel(client: TestClient) -> None:
    body = client.get("/api/v1/prices/current").json()

    assert body["total"] == 4
    summary = [(i["station"]["code"], i["fuel_type"], i["price_uah"]) for i in body["items"]]
    assert summary == [
        ("S1", "A95", 59.5),
        ("S1", "DP", 57.0),
        ("S2", "A95", 56.5),
        ("S3", "LPG", 31.5),
    ]
    assert body["items"][0]["collected_at"] == (T0 + timedelta(days=5)).isoformat()


def test_current_prices_filters_and_paging(client: TestClient) -> None:
    by_region = client.get("/api/v1/prices/current", params={"region": "Київська"}).json()
    by_fuel = client.get("/api/v1/prices/current", params={"fuel_type": "A95"}).json()
    paged = client.get("/api/v1/prices/current", params={"page_size": 3}).json()

    assert by_region["total"] == 2
    assert by_fuel["total"] == 2
    assert (len(paged["items"]), paged["total"]) == (3, 4)


def test_fuel_types_are_listed_with_thresholds_in_uah(client: TestClient) -> None:
    body = client.get("/api/v1/fuel-types").json()

    assert {item["code"]: item["threshold_uah"] for item in body} == {
        "A95": 58.0,
        "A92": 55.0,
        "DP": 59.5,
        "LPG": 33.0,
    }


def test_exceedance_days_per_year(client: TestClient) -> None:
    body = client.get("/api/v1/stats/exceedances", params={"year": 2026}).json()

    assert body == [{"region": "Одеська", "fuel_type": "A95", "days": 3}]


@pytest.mark.parametrize(
    "params",
    [{"year": 2025}, {"year": 2026, "region": "Київська"}, {"year": 2026, "station_id": 2}],
)
def test_exceedance_days_can_be_empty(client: TestClient, params: dict[str, object]) -> None:
    assert client.get("/api/v1/stats/exceedances", params=params).json() == []


def test_exceedance_year_is_validated(client: TestClient) -> None:
    assert client.get("/api/v1/stats/exceedances", params={"year": 1999}).status_code == 422
    assert client.get("/api/v1/stats/exceedances").status_code == 422


def test_seasonal_average_by_calendar_month(client: TestClient) -> None:
    all_regions = client.get("/api/v1/stats/seasonal", params={"fuel_type": "A95"}).json()
    one_region = client.get(
        "/api/v1/stats/seasonal", params={"fuel_type": "A95", "region": "Київська"}
    ).json()

    assert all_regions == [{"month": 11, "avg_uah": 57.0, "measurements": 8}]
    assert one_region == [{"month": 11, "avg_uah": 56.25, "measurements": 2}]


def test_compare_regions_and_stations(client: TestClient) -> None:
    regions = client.get("/api/v1/stats/compare", params={"fuel_type": "A95"}).json()
    stations = client.get(
        "/api/v1/stats/compare", params={"fuel_type": "A95", "by": "station", "limit": 1}
    ).json()

    assert [(r["name"], r["avg_uah"]) for r in regions] == [("Одеська", 57.25), ("Київська", 56.25)]
    assert [(s["name"], s["max_uah"]) for s in stations] == [("S1", 61.0)]


@pytest.mark.parametrize("params", [{"by": "city"}, {"limit": 101}, {"limit": 0}])
def test_compare_parameters_are_validated(client: TestClient, params: dict[str, object]) -> None:
    response = client.get("/api/v1/stats/compare", params={"fuel_type": "A95", **params})

    assert response.status_code == 422


def test_compare_needs_a_fuel_type(client: TestClient) -> None:
    assert client.get("/api/v1/stats/compare").status_code == 422
