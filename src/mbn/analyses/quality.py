"""Data quality checks: pure functions that turn counts into a check result shown on the site.

Each result is a dict: ``{"name", "value", "status", "note"}`` where status is ``ok`` (nothing to
report), ``fixed`` (a problem in the source that the pipeline corrects) or ``warn`` (a limit
readers should know about).
"""

from __future__ import annotations

import itertools
from typing import Any

Check = dict[str, Any]


def check(name: str, value: str, status: str, note: str = "") -> Check:
    if status not in ("ok", "fixed", "warn"):
        raise ValueError(status)
    return {"name": name, "value": value, "status": status, "note": note}


def duplicates(rows: int, unique: int, what: str) -> Check:
    """Rows in the source against distinct records after removing duplicates."""
    dup = rows - unique
    if dup <= 0:
        return check("Duplicates", f"none in {rows:,} {what}", "ok")
    return check(
        "Duplicates", f"{dup:,} of {rows:,} rows ({dup / rows:.1%})", "fixed", f"Counted once: {unique:,} distinct {what}."
    )


def completeness(complete: int, total: int, unit: str, excluded: list[str] | None = None) -> Check:
    """Periods with full records against all periods in the source."""
    status = "ok" if complete == total else "warn"
    note = f"Left out: {', '.join(excluded)}." if excluded else ""
    return check("Completeness", f"{complete} of {total} {unit} complete", status, note)


def empty_files(empty: int, total: int) -> Check:
    if not empty:
        return check("Empty files", f"none of {total}", "ok")
    return check("Empty files", f"{empty} of {total} files have no data", "fixed", "Skipped when reading.")


def continuity(periods: list[int], unit: str = "months") -> Check:
    """Integer periods (for example year * 12 + month) that should follow each other with no gap."""
    if not periods:
        return check("Continuity", f"no {unit}", "warn")
    gaps = sum(1 for a, b in itertools.pairwise(periods) if b != a + 1)
    dupes = len(periods) - len(set(periods))
    if gaps or dupes:
        return check("Continuity", f"{gaps} gaps, {dupes} repeated {unit}", "warn")
    return check("Continuity", f"{len(periods)} {unit}, no gap", "ok")


def revisions(old: dict[float, float], new: dict[float, float], tol: float, unit: str) -> Check:
    """Points already published that changed in the new data (beyond rounding)."""
    common = sorted(set(old) & set(new))
    changed = [x for x in common if abs(old[x] - new[x]) > tol]
    if not common:
        return check("Revisions", "no earlier data to compare", "ok")
    if not changed:
        return check("Revisions", f"none in {len(common)} {unit}", "ok")
    biggest = max(changed, key=lambda x: abs(old[x] - new[x]))
    return check(
        "Revisions",
        f"{len(changed)} of {len(common)} {unit} revised",
        "warn",
        f"Largest change: {old[biggest]:g} to {new[biggest]:g}.",
    )


def summary(datasets: list[dict[str, Any]]) -> dict[str, int]:
    counts = {"ok": 0, "fixed": 0, "warn": 0}
    for d in datasets:
        for c in d["checks"]:
            counts[c["status"]] += 1
    return counts
