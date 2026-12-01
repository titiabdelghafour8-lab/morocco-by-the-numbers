"""The "Data quality" page: what the checks found in each source dataset, rebuilt on every run."""

from __future__ import annotations

import datetime
import os
from typing import Any

import pandas as pd

from datagovma.parsers import abh
from datagovma.store import DatasetStore
from mbn.analyses import quality as q
from mbn.analyses import water
from mbn.config import DATA_DIR
from mbn.findings import prices_page, water_page
from mbn.model.claims import Claim
from mbn.parsers import facilities, others, parliament
from mbn.publish import data_export, site

DATA_FILE = DATA_DIR / "quality.json"
DATASETS: tuple[str, ...] = ()
"""Uses only datasets other pages already watch."""


def _entry(st: DatasetStore, pattern: str, checks: list[q.Check]) -> dict[str, Any]:
    return {**st.source(pattern).as_dict(), "checks": checks}


def parliament_checks(st: DatasetStore) -> dict[str, Any]:
    paths = st.files("parlement/liste-des-questions-*/*.xlsx")
    frames = [parliament.read_questions(p) for p in paths]
    rows = sum(len(f) for f in frames)
    unique = len(parliament.dedupe(frames))
    no_header = sum(1 for p in paths if not any("minist" in str(c).lower() for c in pd.read_excel(p, nrows=0).columns))
    layouts = {tuple(str(c).strip().lower() for c in pd.read_excel(p, nrows=0).columns) for p in paths}
    return _entry(
        st,
        "parlement/liste-des-questions-ecrites-de-la-session-d-avril",
        [
            q.duplicates(rows, unique, "questions"),
            q.check(
                "Header row",
                "missing in 1 file" if no_header == 1 else f"missing in {no_header} files",
                "fixed" if no_header else "ok",
                "Read by column position." if no_header else "",
            ),
            q.check(
                "Column layout",
                f"{len(layouts)} different layouts across {len(paths)} files",
                "fixed" if len(layouts) > 1 else "ok",
                "Columns are found by name, not position.",
            ),
        ],
    )


def startup_checks(st: DatasetStore) -> dict[str, Any]:
    path = st.file("agence-de-developpement-du-digital/donnees-sur-les-startups/bdd-startups-add_2024.xlsx")
    return _entry(
        st,
        "agence-de-developpement-du-digital/donnees-sur-les-startups",
        [q.duplicates(len(pd.read_excel(path)), len(others.startups(path)), "companies")],
    )


def station_checks(st: DatasetStore) -> list[dict[str, Any]]:
    out = []
    for key, (name, pattern, kind) in water_page.STATIONS.items():
        paths = st.files(water_page.ABH + pattern + "/*.xlsx")
        empty = sum(1 for p in paths if kind == "rain" and abh.rain_year_label(pd.read_excel(p, header=None)) is None)
        years = water.year_completeness(water_page.load(st, key))
        bad = years[~years["complete"]]
        excluded = [f"{y - 1}–{str(y)[2:]}" for y in bad.index]
        checks = [q.completeness(int(years["complete"].sum()), len(years), "hydrological years", excluded)]
        if kind == "rain":
            checks.append(q.empty_files(empty, len(paths)))
        entry = _entry(st, water_page.ABH + pattern, checks)
        entry["station"] = name
        out.append(entry)
    return out


def cpi_checks(st: DatasetStore) -> dict[str, Any]:
    prices = data_export.read_json(prices_page.DATA_FILE)
    months = [round(x * 12) for x, *_ in prices["headline"]]
    rev = prices.get("revisions") or q.check("Revisions", "no earlier data to compare", "ok")
    s = prices["summary"]
    return _entry(
        st,
        "haut-commissariat-au-plan/data_i4166",
        [
            q.continuity(months),
            rev,
            q.check(
                "Basket weights",
                "not published",
                "warn",
                f"Estimated from the indices: they rebuild the headline within {s['weights_residual']:.2f} points.",
            ),
            q.check(
                "Announced vs current",
                f"Feb 2023 food: 20.1% announced, {s['food_feb2023']:.1f}% now",
                "warn",
                "HCP revises past months; rates here use today's index.",
            ),
        ],
    )


def credit_checks(st: DatasetStore) -> dict[str, Any]:
    path = next(x for x in st.files("bank-al-maghrib/creances-sur-l-economie*/*.xlsx") if "2026" in x)
    s = others.bam_credit(path)
    dates = pd.to_datetime(pd.read_excel(path, header=None).iloc[2, 1:], errors="coerce").dropna()
    drift = int((~pd.DatetimeIndex(dates).is_month_end).sum())
    return _entry(
        st,
        "bank-al-maghrib/creances-sur-l-economie*",
        [
            q.continuity([y * 12 + (m - 1) for y, m in s.index]),
            q.check(
                "Column dates",
                f"{drift} of {len(dates)} are not month-ends",
                "fixed" if drift else "ok",
                "From October 2018 the dates drift from the 1st to the 23rd; each column is still one month.",
            ),
        ],
    )


def health_checks(st: DatasetStore) -> dict[str, Any]:
    path = st.dirs("ministere-de-la-sante/repartition-des-etablissements-de-soins-de-sante-primaire*/essp-2025.xlsx")[0]
    kept, _ = facilities.count_by_region(path, {"région", "region"}, keep=facilities.PRIMARY_CARE)
    everything, _ = facilities.count_by_region(path, {"région", "region"})
    k, a = sum(kept.values()), sum(everything.values())
    return _entry(
        st,
        "ministere-de-la-sante/repartition-des-etablissements-de-soins-de-sante-primaire*",
        [
            q.check(
                "Mixed categories",
                f"{a - k:,} of {a:,} rows are labs or specialist centres",
                "fixed",
                f"Kept: {k:,} health centres and rural dispensaries.",
            ),
        ],
    )


def fund_checks(st: DatasetStore) -> dict[str, Any]:
    paths = st.files("ammc/stat-hebdo-opcvm-*/*.xls*")
    unreadable = sum(1 for p in paths if others.fund_total(p) is None)
    return _entry(
        st,
        "ammc/stat-hebdo-opcvm-2026",
        [
            q.check(
                "Unreadable reports",
                f"{unreadable} of {len(paths)} weekly files",
                "fixed" if unreadable else "ok",
                "Skipped: no date in the name or no total row." if unreadable else "",
            ),
        ],
    )


def build(st: DatasetStore, updated: str | None = None) -> dict[str, Any]:
    datasets = [
        parliament_checks(st),
        startup_checks(st),
        *station_checks(st),
        cpi_checks(st),
        credit_checks(st),
        health_checks(st),
        fund_checks(st),
    ]
    counts = q.summary(datasets)
    return {
        "datasets": datasets,
        "summary": counts,
        "text": {
            "n_datasets": str(len(datasets)),
            "n_ok": str(counts["ok"]),
            "n_fixed": str(counts["fixed"]),
            "n_warn": str(counts["warn"]),
        },
        "updated": updated or os.environ.get("DATA_DATE") or datetime.date.today().isoformat(),
    }


def render(data: dict[str, Any], nav: str = "") -> str:
    return site.render_page("quality.html", data, nav)


def _status_count(status: str) -> Any:
    return lambda d: d["summary"][status]


CLAIMS: list[Claim] = [
    Claim("Datasets checked", lambda d: len(d["datasets"]), 12, 0),
    Claim(
        "Parliament duplicates (rows)",
        lambda d: int(d["datasets"][0]["checks"][0]["value"].split(" of ")[0].replace(",", "")),
        2939,
        0,
    ),
]
