"""Data contracts reject bad tables before they reach a chart."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pandera.errors
import pytest

from mbn.model import schemas


def _q(**over: object) -> pd.DataFrame:
    row = {
        "kind": "oral",
        "number": "1",
        "date_key": "2022-01-01",
        "date": "2022-01-01",
        "ministry": "m",
        "subject": "s",
        "text": "t",
    }
    row.update(over)
    return pd.DataFrame([row])


def test_valid_questions_pass() -> None:
    schemas.questions(_q())


def test_unknown_question_kind_fails() -> None:
    with pytest.raises(pandera.errors.SchemaError):
        schemas.questions(_q(kind="petition"))


def test_duplicate_questions_fail() -> None:
    with pytest.raises(pandera.errors.SchemaError):
        schemas.questions(pd.concat([_q(), _q()], ignore_index=True))


def test_negative_rain_fails() -> None:
    with pytest.raises(pandera.errors.SchemaError):
        schemas.daily(pd.DataFrame({"date": pd.to_datetime(["2020-01-01"]), "value": [-1.0]}))


def test_missing_rain_is_allowed_but_dates_are_unique() -> None:
    schemas.daily(pd.DataFrame({"date": pd.to_datetime(["2020-01-01"]), "value": [float("nan")]}))
    with pytest.raises(pandera.errors.SchemaError):
        schemas.daily(pd.DataFrame({"date": pd.to_datetime(["2020-01-01"] * 2), "value": [1.0, 2.0]}))


def test_cpi_index_must_be_positive_and_unique_per_month() -> None:
    ok = pd.DataFrame(
        {"city": ["National"], "code": ["GR"], "product": ["GENERAL"], "month": pd.to_datetime(["2020-01-01"]), "index": [100.0]}
    )
    schemas.cpi_long(ok)
    with pytest.raises(pandera.errors.SchemaError):
        schemas.cpi_long(ok.assign(index=[0.0]))
    with pytest.raises(pandera.errors.SchemaError):
        schemas.cpi_long(pd.concat([ok, ok], ignore_index=True))


def _monthly(pairs: list[tuple[int, int]], values: list[float] | None = None) -> pd.Series:
    return pd.Series(values or [1.0] * len(pairs), index=pd.MultiIndex.from_tuples(pairs))


def test_monthly_series_accepts_consecutive_months_across_a_year_end() -> None:
    schemas.monthly_series(_monthly([(2018, 11), (2018, 12), (2019, 1)]))


@pytest.mark.parametrize("pairs", [[(2019, 1), (2019, 3)], [(2019, 2), (2019, 1)], [(2019, 1), (2019, 1)]])
def test_monthly_series_rejects_gaps_disorder_and_duplicates(pairs: list[tuple[int, int]]) -> None:
    with pytest.raises(ValueError):
        schemas.monthly_series(_monthly(pairs))


def test_drifting_header_dates_still_give_one_value_per_month(tmp_path: Path) -> None:
    from mbn.parsers import others

    # as in the real file: month-end dates, then one date per month whose day drifts from the 1st to the 23rd
    months = pd.period_range("2018-10", "2026-08", freq="M")
    dates = [pd.Timestamp("2018-08-31"), pd.Timestamp("2018-09-30")] + [
        pd.Timestamp(year=p.year, month=p.month, day=1 + 22 * k // (len(months) - 1)) for k, p in enumerate(months)
    ]
    rows = [["t", *[None] * len(dates)], ["", *[None] * len(dates)], ["", *dates], ["Crédits des", *range(100, 100 + len(dates))]]
    p = tmp_path / "bam.xlsx"
    pd.DataFrame(rows).to_excel(p, header=False, index=False)
    s = schemas.monthly_series(others.bam_credit(p))
    assert list(s.index)[:3] == [(2018, 8), (2018, 9), (2018, 10)] and len(s) == len(dates)
