from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from mbn.analyses import quality as q


def test_duplicates() -> None:
    assert q.duplicates(10, 10, "rows")["status"] == "ok"
    c = q.duplicates(1028, 802, "companies")
    assert c["status"] == "fixed" and c["value"] == "226 of 1,028 rows (22.0%)" and "802 distinct" in c["note"]


def test_completeness_lists_what_was_left_out() -> None:
    assert q.completeness(5, 5, "years")["status"] == "ok"
    c = q.completeness(49, 58, "years", ["1974–75"])
    assert c["status"] == "warn" and c["note"] == "Left out: 1974–75."


def test_empty_files() -> None:
    assert q.empty_files(0, 4)["status"] == "ok"
    assert q.empty_files(3, 61)["value"] == "3 of 61 files have no data"


def test_continuity_finds_gaps_and_repeats() -> None:
    assert q.continuity([1, 2, 3])["status"] == "ok"
    assert q.continuity([1, 3, 3])["value"] == "2 gaps, 1 repeated months"
    assert q.continuity([])["status"] == "warn"


def test_revisions_ignore_rounding_and_report_the_largest() -> None:
    old = {2023.083: 20.1, 2024.0: 4.3, 2025.0: 3.4}
    new = {2023.083: 20.8, 2024.0: 4.31, 2026.0: 1.0}
    c = q.revisions(old, new, tol=0.05, unit="months")
    assert c["value"] == "1 of 2 months revised" and "20.1 to 20.8" in c["note"]
    assert q.revisions({}, new, 0.05, "months")["status"] == "ok"


@given(st.dictionaries(st.floats(2000, 2030), st.floats(-50, 50), max_size=20))
def test_unchanged_data_has_no_revisions(points: dict[float, float]) -> None:
    assert q.revisions(points, dict(points), 0.0, "months")["status"] == "ok"


def test_unknown_status_is_refused_and_summary_counts() -> None:
    with pytest.raises(ValueError):
        q.check("x", "y", "bad")
    s = q.summary([{"checks": [q.check("a", "", "ok"), q.check("b", "", "warn")]}, {"checks": [q.check("c", "", "fixed")]}])
    assert s == {"ok": 1, "fixed": 1, "warn": 1}
