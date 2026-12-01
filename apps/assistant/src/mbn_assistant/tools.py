"""The assistant's tools: each reads the published data (or the live portal) and returns data + sources.

The model never computes a published number itself: it asks a tool, and the guardrails check that every
number in its answer appears in a tool result. Every result carries the datasets it came from (title,
publisher, link) and any warnings ``data/quality.json`` records for those datasets.

No tool returns personal data: the published files hold counts and totals only, and portal search returns
titles, publishers and links, never maintainers or contact details.
"""

from __future__ import annotations

import calendar
import csv
import datetime as dt
import json
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from datagovma import ckan
from datagovma.config import DATASET_URL, Source
from mbn.analyses.arabic import normalise as normalise_ar
from mbn.config import DATA_DIR
from mbn.findings.registry import FINDINGS
from mbn_assistant.providers.base import ToolSpec

Fetch = Callable[[str], dict[str, Any]]


@dataclass(frozen=True)
class ToolResult:
    data: dict[str, Any]
    sources: tuple[Source, ...] = ()
    caveats: tuple[str, ...] = ()
    error: str | None = None

    def as_payload(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "data": self.data,
            "sources": [s.as_dict() for s in self.sources],
            "caveats": list(self.caveats),
        }
        if self.error:
            out["error"] = self.error
        return out


class ToolError(Exception):
    def __init__(self, message: str, data: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.data = data or {}


def fold(text: str) -> str:
    """Lower case, no accents (Latin) and normalised letters (Arabic), for matching names."""
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c) or "؀" <= c <= "ۿ")
    return normalise_ar(t)


# --- series catalogue ------------------------------------------------------------------------------
@dataclass(frozen=True)
class Series:
    key: str
    """Key in data/morocco_by_the_numbers.json."""
    label: str
    unit: str
    frequency: str
    source: str
    columns: tuple[str, ...] = ("period", "value")
    caveat: str = ""


BREAK_2017 = "HCP changed its employment survey method in 2017: compare jobless rates from 2017 on only."
CPI_NOTE = "Rates are year-on-year changes calculated from the HCP price index (base 100 in 2017)."
DROUGHT_GAPS = "Years with too many missing days are left out of the drought index."
FACILITIES_SCOPE = (
    "Counts are public facilities, not beds or staff; private clinics are excluded and the hospital list has no "
    "university hospitals."
)
FACILITIES_NO_ADDRESS = "The data has no addresses or coordinates: it cannot tell which centre is nearest."
PARLIAMENT_MODEL = (
    "Topics come from a statistical topic model over the question subjects; 'mixed' topics group questions by place."
)
PARLIAMENT_SHARES = "Shares are of all written and oral questions in that year."
PORTAL_NOT_ANALYSED = "These datasets have not been analysed by this assistant: it can point to them but not quote figures."
FIXED_CAVEATS = (
    BREAK_2017,
    CPI_NOTE,
    DROUGHT_GAPS,
    FACILITIES_SCOPE,
    FACILITIES_NO_ADDRESS,
    PARLIAMENT_MODEL,
    PARLIAMENT_SHARES,
    PORTAL_NOT_ANALYSED,
)
"""Caveats written by this app (translated in i18n.py); others come from data/quality.json, in English."""

SERIES: dict[str, Series] = {
    "unemployment_total": Series("u_total", "Unemployment rate, national", "%", "quarterly", "u_age", caveat=BREAK_2017),
    "unemployment_youth": Series("u_youth", "Unemployment rate, ages 15-24", "%", "quarterly", "u_age", caveat=BREAK_2017),
    "unemployment_young_women": Series(
        "u_youth_w", "Unemployment rate, women aged 15-24", "%", "quarterly", "u_age", caveat=BREAK_2017
    ),
    "unemployment_no_diploma": Series("u_none", "Unemployment rate, no diploma", "%", "quarterly", "u_dip", caveat=BREAK_2017),
    "unemployment_mid_diploma": Series(
        "u_mid", "Unemployment rate, mid-level diploma", "%", "quarterly", "u_dip", caveat=BREAK_2017
    ),
    "unemployment_higher_diploma": Series(
        "u_high", "Unemployment rate, higher diploma", "%", "quarterly", "u_dip", caveat=BREAK_2017
    ),
    "inflation_headline": Series("infl", "Consumer prices, change over 12 months", "%", "monthly", "cpi", caveat=CPI_NOTE),
    "inflation_food": Series("infl_food", "Food prices, change over 12 months", "%", "monthly", "cpi", caveat=CPI_NOTE),
    "gdp_growth": Series("gdp_growth", "GDP, change on the same quarter a year earlier", "%", "quarterly", "gdp"),
    "bank_credit_growth": Series("credit", "Bank credit to the economy, change over 12 months", "%", "monthly", "credit"),
    "investment_funds_assets": Series("funds", "Assets held in investment funds (OPCVM)", "billion dirhams", "monthly", "funds"),
    "cereal_harvest": Series("cereals", "Cereal harvest", "million tonnes", "yearly", "cereals"),
    "souss_river_flow": Series("flow", "Souss river at Aït Melloul, mean flow", "m3/s", "yearly", "flow"),
    "souss_rainfall": Series("rain", "Rainfall at the Youssef Ben Tachfine dam", "mm", "yearly", "rain"),
    "health_insurance_coverage": Series("amo", "Population covered by basic health insurance (AMO)", "%", "yearly", "amo"),
    "internet_subscriptions": Series("internet", "Internet subscriptions per 100 people", "per 100 people", "yearly", "internet"),
    "mobile_subscriptions": Series("mobile", "Mobile lines per 100 people", "per 100 people", "yearly", "mobile"),
    "pension_contributors_per_pensioner": Series(
        "pension_ratio", "Pension contributors per pensioner", "ratio", "yearly", "pensions"
    ),
    "appeal_court_cases": Series("appeal", "Cases registered at the ordinary appeal courts", "cases", "yearly", "courts"),
    "road_deaths": Series(
        "roads",
        "Road deaths and accidents",
        "people",
        "yearly",
        "roads",
        ("year", "deaths", "accidents", "deaths_in_towns", "deaths_outside_towns"),
    ),
    "corruption_perceptions_index": Series(
        "corr", "Corruption Perceptions Index: score (0-100) and world rank", "score", "yearly", "corr", ("year", "score", "rank")
    ),
}


STALE = "Latest data published: {as_of}, more than a year ago; nothing newer is available in this dataset."
"""Added by the toolbox when a result's ``as_of`` is more than a year old (translated in i18n.py)."""


def period_end(as_of: str) -> dt.date | None:
    """Last day of a period written as YYYY, YYYY-MM or YYYY-Qn."""
    if m := re.fullmatch(r"(\d{4})-(\d{2})", as_of):
        y, mo = int(m[1]), int(m[2])
        return dt.date(y, mo, calendar.monthrange(y, mo)[1])
    if m := re.fullmatch(r"(\d{4})-Q([1-4])", as_of):
        y, q = int(m[1]), int(m[2])
        return dt.date(y, 3 * q, calendar.monthrange(y, 3 * q)[1])
    if m := re.fullmatch(r"(\d{4})", as_of):
        return dt.date(int(m[1]), 12, 31)
    return None


def stale_caveat(as_of: str, today: dt.date) -> str | None:
    """A caveat when the latest data ends more than a year before today, so old figures are not read as current."""
    end = period_end(as_of)
    if end is None or (today - end).days <= 365:
        return None
    return STALE.format(as_of=as_of)


def period_label(x: float, frequency: str) -> str | int:
    """2018.083 -> '2018-02' (monthly), 2006.25 -> '2006-Q2' (quarterly), years stay integers."""
    year = int(x + 1e-6)
    frac = x - year
    if frequency == "monthly":
        return f"{year}-{round(frac * 12) + 1:02d}"
    if frequency == "quarterly":
        return f"{year}-Q{round(frac * 4) + 1}"
    return year


# --- the toolbox ---------------------------------------------------------------------------------
def _portal_fetch(url: str) -> dict[str, Any]:
    return ckan.get_json(url, retries=2, backoff=1.0)


@dataclass
class Toolbox:
    data_dir: Path = DATA_DIR
    fetch: Fetch = _portal_fetch
    today: Callable[[], dt.date] = dt.date.today
    _json: dict[str, dict[str, Any]] = field(default_factory=dict, repr=False)

    # data files, read once
    def _file(self, name: str) -> dict[str, Any]:
        if name not in self._json:
            with open(self.data_dir / f"{name}.json", encoding="utf-8") as f:
                self._json[name] = json.load(f)
        return self._json[name]

    @property
    def findings(self) -> dict[str, Any]:
        return self._file("morocco_by_the_numbers")

    @cached_property
    def _quality(self) -> list[dict[str, Any]]:
        datasets: list[dict[str, Any]] = self._file("quality")["datasets"]
        return datasets

    def _src(self, *keys: str, file: str = "morocco_by_the_numbers") -> tuple[Source, ...]:
        src = self._file(file)["src"]
        return tuple(Source(**src[k]) for k in keys if k in src)

    def _quality_caveats(self, sources: tuple[Source, ...]) -> tuple[str, ...]:
        urls = {s.url for s in sources}
        return tuple(
            f"{d['title']}: {c['name']}: {c['value']}. {c['note']}".strip()
            for d in self._quality
            if d["url"] in urls
            for c in d["checks"]
            if c["status"] == "warn"
        )

    # dispatch
    def specs(self) -> list[ToolSpec]:
        return [ToolSpec(name, desc, params) for name, (desc, params, _) in self._tools().items()]

    def run(self, name: str, args: dict[str, Any]) -> ToolResult:
        tools = self._tools()
        if name not in tools:
            return ToolResult({}, error=f"unknown tool {name!r}; tools: {', '.join(tools)}")
        _, params, fn = tools[name]
        unknown = set(args) - set(params.get("properties", {}))
        if unknown:
            return ToolResult({}, error=f"unknown argument(s) {sorted(unknown)} for {name}")
        try:
            r = fn(**args)
        except ToolError as e:
            return ToolResult(e.data, error=str(e))
        except (TypeError, ValueError, KeyError) as e:
            return ToolResult({}, error=f"{name} failed: {e}")
        as_of = r.data.get("as_of")
        stale = stale_caveat(str(as_of), self.today()) if as_of else None
        caveats = ((stale,) if stale else ()) + r.caveats
        caveats += tuple(c for c in self._quality_caveats(r.sources) if c not in caveats)
        return ToolResult(r.data, r.sources, caveats, r.error)

    def _tools(self) -> dict[str, tuple[str, dict[str, Any], Callable[..., ToolResult]]]:
        def obj(props: dict[str, Any] | None = None, required: list[str] | None = None) -> dict[str, Any]:
            return {"type": "object", "properties": props or {}, "required": required or []}

        s = {"type": "string"}
        i = {"type": "integer"}
        return {
            "list_findings": (
                "List the 21 published findings of Morocco by the Numbers (id, title, theme). Use get_finding for the figures.",
                obj(),
                self.list_findings,
            ),
            "get_finding": (
                "The checked figures behind one finding, with their sources. id from list_findings, e.g. 'roads', 'youth', 'water'.",
                obj({"id": s}, ["id"]),
                self.get_finding,
            ),
            "get_series": (
                "Values of a time series (by year, quarter or month), with unit and source. Without years, the latest 24 points. "
                "Names: " + ", ".join(SERIES) + ".",
                obj({"name": {"type": "string", "enum": list(SERIES)}, "start_year": i, "end_year": i}, ["name"]),
                self.get_series,
            ),
            "prices": (
                "Consumer prices in one of 18 cities for the latest month (HCP index, base 100 in 2017): change over 12 months "
                "and over 1 month, by product group. city e.g. 'Fès'; product a French name ('alimentaires', 'viande') or a "
                "code ('01' food). city 'National' for the whole country. Without city: headline figures and the list of cities.",
                obj({"city": s, "product": s}),
                self.prices,
            ),
            "drought": (
                "Drought and rain in the Souss (Agadir region): latest 12-month drought index (SPI), dry years since 1969, "
                "rainfall trend, river flow before and after 2000.",
                obj(),
                self.drought,
            ),
            "facilities": (
                "Public health centres, hospitals and primary schools per resident, by region (2024 census population), plus "
                "national totals. No addresses or coordinates.",
                obj({"region": s}),
                self.facilities,
            ),
            "parliament_topics": (
                "What MPs asked the government about, 2017-2023: topics (names in Arabic, French and English), share of "
                "questions per year, change, and sample question subjects. Topics and years only, never names of MPs.",
                obj({"query": s, "year": i}),
                self.parliament_topics,
            ),
            "data_quality": (
                "Data quality checks for a dataset (duplicates, gaps, revisions): use them as caveats. dataset: words of its title.",
                obj({"dataset": s}),
                self.data_quality,
            ),
            "search_portal": (
                "Search data.gov.ma live for datasets this assistant has not analysed. Returns titles, publishers and links only.",
                obj({"query": s}, ["query"]),
                self.search_portal,
            ),
        }

    # --- tools -----------------------------------------------------------------------------------
    def list_findings(self) -> ToolResult:
        return ToolResult({"findings": [{"id": f.id, "title": f.title, "group": f.group} for f in FINDINGS]})

    def get_finding(self, id: str) -> ToolResult:
        by_id = {f.id: f for f in FINDINGS}
        if id not in by_id:
            raise ToolError(f"unknown finding {id!r}; ids: {', '.join(by_id)}")
        f = by_id[id]
        figures = [{"label": c.text, "value": round(float(c.value(self.findings)), 2)} for c in f.claims]
        caveats = (BREAK_2017,) if f.group == "work" else ()
        return ToolResult({"id": f.id, "title": f.title, "figures": figures}, self._src(*f.sources), caveats)

    def get_series(self, name: str, start_year: int | None = None, end_year: int | None = None) -> ToolResult:
        if name not in SERIES:
            raise ToolError(f"unknown series {name!r}; names: {', '.join(SERIES)}")
        s = SERIES[name]
        rows = [[period_label(r[0], s.frequency), *r[1:]] for r in self.findings[s.key]]
        lo, hi = start_year or -1, end_year or 10_000
        picked = [r for r in rows if lo <= int(str(r[0])[:4]) <= hi]
        if start_year is None and end_year is None:
            picked = picked[-24:]
        data = {
            "name": name,
            "label": s.label,
            "unit": s.unit,
            "frequency": s.frequency,
            "columns": list(s.columns),
            "points": picked,
            "latest": rows[-1],
            "first_period": rows[0][0],
            "as_of": str(rows[-1][0]),
        }
        return ToolResult(data, self._src(s.source), (s.caveat,) if s.caveat else ())

    @cached_property
    def _prices_rows(self) -> list[dict[str, Any]]:
        with open(self.data_dir / "prices_latest.csv", encoding="utf-8") as f:
            return [
                {
                    "month": r["month"],
                    "city": r["city"],
                    "code": r["code"],
                    "product": r["product_fr"],
                    "index_2017_100": float(r["index_2017_100"]),
                    "yoy_pct": float(r["yoy_pct"]),
                    "mom_pct": float(r["mom_pct"]),
                }
                for r in csv.DictReader(f)
            ]

    def prices(self, city: str | None = None, product: str | None = None) -> ToolResult:
        p = self._file("prices")
        summ = p["summary"]
        national = {
            "month": summ["latest"],
            "headline_yoy": summ["headline_yoy"],
            "food_yoy": summ["food_yoy"],
            "headline_mom": summ["headline_mom"],
        }
        src = self._src("cpi", file="prices")
        cities = sorted({r["city"] for r in self._prices_rows} - {"National"})
        if not city:
            return ToolResult({"national": national, "cities": cities, "as_of": national["month"]}, src, (CPI_NOTE,))
        if fold(city) in ("national", "maroc", "morocco", "المغرب"):
            city = "National"
        match = [c for c in [*cities, "National"] if fold(c) == fold(city)] or [c for c in cities if fold(city) in fold(c)]
        if not match:
            raise ToolError(f"no price index for {city!r}; cities: {', '.join(cities)}", {"cities": cities})
        rows = [r for r in self._prices_rows if r["city"] == match[0]]
        if product:
            q = fold(product)
            rows = [r for r in rows if r["code"] == product or (not q.isdigit() and q in fold(r["product"]))]
        else:
            rows = [r for r in rows if len(r["code"]) == 2]
        data = {"month": national["month"], "as_of": national["month"], "city": match[0], "rows": rows[:25], "national": national}
        return ToolResult(data, src, (CPI_NOTE,))

    def drought(self) -> ToolResult:
        w = self._file("water")
        keep = [
            "first_year",
            "last_year",
            "spi12_latest",
            "spi12_latest_month",
            "spi12_latest_class",
            "dry_years",
            "years_with_spi",
            "driest_year",
            "driest_spi",
            "rain_mean",
            "trend_mm_per_decade",
            "trend_pct_per_decade",
            "trend_direction",
            "flow_before",
            "flow_after",
            "share_ratio_pct",
        ]
        data = {k: w["summary"][k] for k in keep} | {"station": w["station"], "as_of": w["summary"]["spi12_latest_month"]}
        data["notes"] = {
            "spi": "SPI below -1 is a dry year; between -1 and 1 near normal. Hydrological years run September to August.",
            "flow": "flow_before: mean river flow 1971-1999 (m3/s); flow_after: since 2000.",
        }
        caveats = (DROUGHT_GAPS,)
        return ToolResult(data, self._src("ybt", "aitmelloul_flow", file="water"), caveats)

    def facilities(self, region: str | None = None) -> ToolResult:
        d = self.findings
        rows = [
            {
                "region": r[0],
                "primary_care_per_100k": r[1],
                "hospitals_per_million": r[2],
                "primary_schools_per_100k": r[3],
                "population_2024": r[4],
            }
            for r in d["services"]
        ]
        if region:
            picked = [r for r in rows if fold(region) in fold(r["region"])]
            if not picked:
                raise ToolError(f"unknown region {region!r}; regions: {', '.join(r['region'] for r in rows)}")
            rows = picked
        caveats = (FACILITIES_SCOPE, FACILITIES_NO_ADDRESS)
        units = {
            "primary_care_per_100k": "public primary health centres and dispensaries per 100,000 residents",
            "hospitals_per_million": "public hospitals per 1,000,000 residents",
            "primary_schools_per_100k": "public primary schools per 100,000 residents",
            "population_2024": "residents, 2024 census (HCP)",
        }
        data = {"regions": rows, "units": units, "national_totals": d["services_totals"]}
        return ToolResult(data, self._src("primary_care", "hospitals", "schools"), caveats)

    def parliament_topics(self, query: str | None = None, year: int | None = None) -> ToolResult:
        p = self._file("parliament")
        years = [str(y) for y in p["years"]]
        topics = p["topics"]
        if query:
            q = fold(query)
            topics = [
                t
                for t in topics
                if any(q in fold(t[k]) for k in ("en", "fr", "ar", "note")) or any(q in fold(w) for w in t["words"])
            ]
        else:
            topics = sorted(topics, key=lambda t: -t["size"])[:10]
        if year is not None and str(year) not in years:
            raise ToolError(f"no data for {year}; years: {', '.join(years)}")
        out = [
            {
                "en": t["en"],
                "fr": t["fr"],
                "ar": t["ar"],
                "kind": t["kind"],
                "questions": t["size"],
                "share_pct": {y: s for y, s in zip(years, t["share"], strict=True) if year is None or y == str(year)},
                "change_points": t["change"],
                "sample_subjects": t["examples"][:5],
            }
            for t in topics
        ]
        data = {"questions_total": p["summary"]["questions"], "years": years, "as_of": years[-1], "topics": out}
        caveats = (PARLIAMENT_MODEL, PARLIAMENT_SHARES)
        return ToolResult(data, self._src("parliament", "oral", file="parliament"), caveats)

    def data_quality(self, dataset: str | None = None) -> ToolResult:
        ds = self._quality
        if dataset:
            q = fold(dataset)
            ds = [d for d in ds if all(w in fold(d["title"] + " " + d["org"] + " " + d["url"]) for w in q.split())]
        q_data = self._file("quality")
        data = {"summary": q_data["summary"], "datasets": ds}
        return ToolResult(data, tuple(Source(d["title"], d["org"], d["url"]) for d in ds))

    def search_portal(self, query: str) -> ToolResult:
        try:
            hits = ckan.find(query, rows=5, fetch=self.fetch)
        except Exception as e:
            raise ToolError(f"the portal data.gov.ma could not be reached ({type(e).__name__})") from e
        results = [
            {
                "title": h.get("title") or h["name"],
                "org": (h.get("organization") or {}).get("title", ""),
                "url": DATASET_URL + h["name"],
            }
            for h in hits
        ]
        data = {"query": query, "results": results, "analysed": False}
        caveats = (PORTAL_NOT_ANALYSED,)
        return ToolResult(data, tuple(Source(**r) for r in results), caveats)
