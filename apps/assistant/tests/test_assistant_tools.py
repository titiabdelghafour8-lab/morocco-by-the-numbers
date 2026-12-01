"""The data tools on the committed data files: every result carries its sources, no API calls."""

from __future__ import annotations

import json
from typing import Any

import pytest

from mbn_assistant.tools import Toolbox


@pytest.fixture(scope="module")
def tb() -> Toolbox:
    return Toolbox(fetch=_no_network)


def _no_network(url: str) -> dict[str, Any]:
    raise AssertionError(f"unexpected network call: {url}")


def test_every_tool_has_a_spec_with_a_json_schema(tb: Toolbox) -> None:
    names = {s.name for s in tb.specs()}
    assert names == {
        "list_findings",
        "get_finding",
        "get_series",
        "prices",
        "drought",
        "facilities",
        "parliament_topics",
        "data_quality",
        "search_portal",
    }
    for s in tb.specs():
        assert s.parameters["type"] == "object"
        assert s.description


def test_list_findings_gives_the_21_findings(tb: Toolbox) -> None:
    r = tb.run("list_findings", {})
    assert len(r.data["findings"]) == 21
    assert {"id", "title", "group"} <= set(r.data["findings"][0])


def test_get_finding_evaluates_its_claims_on_the_data_and_cites_sources(tb: Toolbox) -> None:
    r = tb.run("get_finding", {"id": "roads"})
    figures = {f["label"]: f["value"] for f in r.data["figures"]}
    assert figures["Road deaths 2024"] == 4024
    assert [s.org for s in r.sources] == ["NARSA"] or r.sources[0].url.startswith("https://data.gov.ma/")
    assert r.sources


def test_unknown_finding_is_an_error_listing_valid_ids(tb: Toolbox) -> None:
    r = tb.run("get_finding", {"id": "nope"})
    assert r.error and "roads" in r.error


def test_youth_unemployment_series_has_quarter_labels_and_the_2017_caveat(tb: Toolbox) -> None:
    r = tb.run("get_series", {"name": "unemployment_youth", "start_year": 2025, "end_year": 2025})
    periods = [p[0] for p in r.data["points"]]
    assert periods[0] == "2025-Q1"
    assert all(p.startswith("2025") for p in periods)
    assert r.data["unit"] == "%"
    assert any("2017" in c for c in r.caveats)
    assert r.sources[0].org == "HCP"


def test_series_without_range_returns_the_latest_points(tb: Toolbox) -> None:
    r = tb.run("get_series", {"name": "inflation_food"})
    assert 0 < len(r.data["points"]) <= 24
    assert r.data["latest"] == r.data["points"][-1]
    assert r.data["latest"][0] == "2026-08"


def test_multi_column_series_names_its_columns(tb: Toolbox) -> None:
    r = tb.run("get_series", {"name": "road_deaths"})
    assert r.data["columns"][:2] == ["year", "deaths"]
    assert r.data["latest"][:2] == [2024, 4024]


def test_unknown_series_lists_the_valid_names(tb: Toolbox) -> None:
    r = tb.run("get_series", {"name": "bananas"})
    assert r.error and "unemployment_youth" in r.error


def test_food_prices_in_fes(tb: Toolbox) -> None:
    r = tb.run("prices", {"city": "fes", "product": "alimentaires"})
    rows = r.data["rows"]
    assert rows and all(row["city"] == "Fès" for row in rows)
    assert any(row["code"] == "01" for row in rows)
    assert r.data["month"] == "2026-08"
    assert r.sources[0].org == "HCP"
    assert "national" in r.data


def test_prices_for_an_unknown_city_lists_the_18_cities(tb: Toolbox) -> None:
    r = tb.run("prices", {"city": "Ifrane"})
    assert r.error and len(r.data["cities"]) == 18


def test_drought_gives_the_latest_spi_and_cites_the_basin_agency(tb: Toolbox) -> None:
    r = tb.run("drought", {})
    assert r.data["spi12_latest"] == -0.58
    assert r.data["spi12_latest_month"] == "2024-08"
    assert any("Souss" in s.org for s in r.sources)


def test_facilities_by_region_gives_rates_and_no_invented_counts(tb: Toolbox) -> None:
    r = tb.run("facilities", {"region": "souss"})
    (row,) = r.data["regions"]
    assert row["region"] == "Souss-Massa"
    assert {"primary_care_per_100k", "hospitals_per_million", "primary_schools_per_100k", "population_2024"} <= set(row)
    assert r.data["national_totals"]["primary_care"] == 3086
    assert "100,000 residents" in r.data["units"]["primary_care_per_100k"]  # units in words, not only in field names
    assert any("coordinates" in c or "address" in c for c in r.caveats)


def test_parliament_topics_matches_water_in_three_languages(tb: Toolbox) -> None:
    for q in ["water", "eau", "الماء"]:
        r = tb.run("parliament_topics", {"query": q})
        names = [t["en"] for t in r.data["topics"]]
        assert any("Water" in n for n in names), q


def test_parliament_topics_for_a_year_returns_that_years_share(tb: Toolbox) -> None:
    r = tb.run("parliament_topics", {"query": "water", "year": 2023})
    t = r.data["topics"][0]
    assert set(t["share_pct"]) == {"2023"}


def test_parliament_output_has_no_member_fields(tb: Toolbox) -> None:
    r = tb.run("parliament_topics", {})
    text = json.dumps(r.as_payload(), ensure_ascii=False).lower()
    for field in ["depute", "député", "member", "النائب", "author", "auteur"]:
        assert f'"{field}' not in text


def test_data_quality_for_a_dataset(tb: Toolbox) -> None:
    r = tb.run("data_quality", {"dataset": "startups"})
    (ds,) = r.data["datasets"]
    assert ds["checks"]
    assert r.sources[0].url == ds["url"]


def test_data_quality_warnings_are_attached_as_caveats(tb: Toolbox) -> None:
    r = tb.run("drought", {})
    assert r.caveats  # the rain stations have warnings in data/quality.json


def test_search_portal_returns_titles_publishers_and_links_only() -> None:
    calls: list[str] = []

    def fetch(url: str) -> dict[str, Any]:
        calls.append(url)
        return {
            "result": {
                "count": 1,
                "results": [
                    {
                        "name": "liste-des-pharmacies",
                        "title": "Liste des pharmacies",
                        "organization": {"title": "Ministère de la Santé"},
                        "maintainer_email": "someone@example.ma",
                    }
                ],
            }
        }

    r = Toolbox(fetch=fetch).run("search_portal", {"query": "pharmacies de garde"})
    assert "q=pharmacies+de+garde" in calls[0]
    (hit,) = r.data["results"]
    assert hit == {
        "title": "Liste des pharmacies",
        "org": "Ministère de la Santé",
        "url": "https://data.gov.ma/data/fr/dataset/liste-des-pharmacies",
    }
    assert r.data["analysed"] is False
    assert r.sources[0].title == "Liste des pharmacies"


def test_search_portal_failure_is_an_error_not_a_crash() -> None:
    def fetch(url: str) -> dict[str, Any]:
        raise OSError("offline")

    r = Toolbox(fetch=fetch).run("search_portal", {"query": "x"})
    assert r.error and "portal" in r.error


def test_unknown_tool_and_bad_arguments_are_errors(tb: Toolbox) -> None:
    assert tb.run("rm_rf", {}).error
    assert tb.run("get_series", {"nme": "x"}).error


def test_payload_is_json_serialisable(tb: Toolbox) -> None:
    for name, args in [("prices", {"city": "Rabat"}), ("drought", {}), ("facilities", {}), ("get_finding", {"id": "water"})]:
        json.dumps(tb.run(name, args).as_payload())
