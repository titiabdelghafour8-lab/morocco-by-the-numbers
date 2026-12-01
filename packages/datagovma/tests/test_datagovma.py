"""datagovma on its own: no network, trimmed real files from the portal."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from datagovma import ckan, download
from datagovma.parsers import abh, hcp
from datagovma.store import DatasetStore

FIX = Path(__file__).parent / "fixtures"


def _portal(datasets: list[dict[str, Any]]) -> ckan.Fetch:
    def fetch(url: str) -> dict[str, Any]:
        start = int(url.split("start=")[1].split("&")[0])
        rows = int(url.split("rows=")[1].split("&")[0])
        return {"result": {"count": len(datasets), "results": datasets[start : start + rows]}}

    return fetch


def test_find_sends_the_query_and_returns_the_results() -> None:
    urls: list[str] = []

    def fetch(url: str) -> dict[str, Any]:
        urls.append(url)
        return {"result": {"count": 1, "results": [{"name": "liste-des-pharmacies"}]}}

    assert ckan.find("pharmacies de garde", rows=3, fetch=fetch) == [{"name": "liste-des-pharmacies"}]
    assert urls == [ckan.CKAN_API + "/package_search?q=pharmacies+de+garde&rows=3"]


def test_watch_and_diff() -> None:
    portal = _portal([{"name": "data_i4166", "metadata_modified": "2026-10-30T10:55:18.123Z"}])
    state = ckan.watched_state(["data_i41*"], fetch=portal)
    assert state == {"data_i4166": "2026-10-30T10:55:18"}
    assert ckan.diff_states({"data_i4166": "2026-01-01T00:00:00"}, state) == ["- `data_i4166`: updated 2026-10-30"]


def test_unique_file_names() -> None:
    used: set[str] = set()
    assert download.filename_for({"url": "https://x/a.xlsx", "id": "1"}, used) == "a.xlsx"
    assert download.filename_for({"url": "https://x/a.xlsx", "id": "2"}, used) == "a_2.xlsx"


def test_store_and_source(tmp_path: Path) -> None:
    d = tmp_path / "hcp" / "data_i1"
    d.mkdir(parents=True)
    (d / "x_data.xlsx").write_bytes(b"")
    (d / "metadata.json").write_text(json.dumps({"title": "T", "name": "data_i1", "organization": {"title": "HCP"}}), "utf-8")
    st = DatasetStore(tmp_path)
    assert Path(st.file("hcp/data_i1/*_data.xlsx")).name == "x_data.xlsx"
    assert st.source("hcp/data_i1").url.endswith("/data_i1")


def test_hcp_prices_are_tidy() -> None:
    long = hcp.cpi_long(hcp.read_data_sheet(FIX / "hcp_i4166_data.xlsx"))
    assert list(long.columns) == ["city", "code", "product", "month", "index"]
    assert long["month"].max() == pd.Timestamp("2026-08-01")


def test_daily_rain_and_flow() -> None:
    rain = abh.station_daily([str(FIX / "abh_rain.xlsx")], "rain")
    assert len(rain) == 365 and round(rain["value"].sum(), 1) == 118.7
    flow = abh.station_daily([str(FIX / "debits-moyens-journaliers_ait-melloul-_-2023-2024.xlsx")], "flow")
    assert flow["date"].min() == pd.Timestamp("2023-09-01")


def test_download_skips_existing_and_reports_failures(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(download.time, "sleep", lambda s: None)
    src = tmp_path / "src.xlsx"
    src.write_bytes(b"data")
    dest = str(tmp_path / "out.xlsx")
    assert download.download(src.as_uri(), dest) == ("ok", 4)
    assert download.download(src.as_uri(), dest) == ("skipped", 4)
    status, size = download.download((tmp_path / "missing.xlsx").as_uri(), str(tmp_path / "x.xlsx"))
    assert status.startswith("failed") and size == 0


def test_download_all_writes_catalogue_manifest_and_metadata(tmp_path: Path, monkeypatch: Any) -> None:
    src = tmp_path / "remote.xlsx"
    src.write_bytes(b"12345")
    catalogue = [
        {
            "name": "data_i1",
            "title": "T",
            "organization": {"name": "hcp"},
            "groups": [],
            "resources": [{"id": "r1", "url": src.as_uri(), "format": "XLSX"}, {"id": "r2", "url": ""}],
        },
        {"name": "other", "organization": None, "resources": []},
    ]
    monkeypatch.setattr(download.ckan, "search", lambda **kw: iter(catalogue))
    out = tmp_path / "datasets"
    rows = download.download_all(str(out), ["data_i*"])
    assert [r["status"] for r in rows] == ["ok"]
    assert (out / "hcp" / "data_i1" / "remote.xlsx").read_bytes() == b"12345"
    assert (out / "_manifest.csv").exists() and (out / "_catalog.json").exists()
    assert json.loads((out / "hcp" / "data_i1" / "metadata.json").read_text("utf-8"))["name"] == "data_i1"


def test_get_json_retries_then_raises(monkeypatch: Any) -> None:
    monkeypatch.setattr(ckan.time, "sleep", lambda s: None)
    calls = []

    def boom(*a: Any, **k: Any) -> Any:
        calls.append(1)
        raise OSError("down")

    monkeypatch.setattr(ckan.urllib.request, "urlopen", boom)
    with pytest.raises(OSError):
        ckan.get_json("https://example.invalid/x", retries=3)
    assert len(calls) == 3
