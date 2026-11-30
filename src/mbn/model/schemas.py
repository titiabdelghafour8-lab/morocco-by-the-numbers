"""Data contracts (pandera) at the boundaries between parsers and analyses.

Each function validates a table and returns it unchanged, so it can wrap a parser call.
Bad data fails here, loudly, before it reaches a chart.
"""

from __future__ import annotations

import itertools

import pandas as pd
import pandera.pandas as pa
from pandera.pandas import Check, Column, DataFrameSchema

QUESTIONS = DataFrameSchema(
    {
        "kind": Column(str, Check.isin(["oral", "written"])),
        "number": Column(str),
        "date_key": Column(str),
        "ministry": Column(str),
        "subject": Column(str),
        "text": Column(str),
    },
    unique=["kind", "number", "date_key"],
    strict=False,
)

DAILY = DataFrameSchema(
    {
        "date": Column("datetime64[ns]", unique=True),
        "value": Column(float, Check.ge(0), nullable=True),
    },
    strict=True,
)

CPI_LONG = DataFrameSchema(
    {
        "city": Column(str),
        "code": Column(str),
        "product": Column(str),
        "month": Column("datetime64[ns]"),
        "index": Column(float, Check.gt(0)),
    },
    unique=["city", "code", "month"],
    strict=True,
)

FACILITY_COUNTS = DataFrameSchema(
    {"region": Column(str, unique=True), "count": Column(int, Check.ge(0))},
)


def monthly_series(s: pd.Series) -> pd.Series:
    """A Series indexed by (year, month): every month once, in order, with no gap."""
    months = [y * 12 + (m - 1) for y, m in s.index]
    if len(set(months)) != len(months):
        raise ValueError("a month appears more than once")
    gaps = [(a, b) for a, b in itertools.pairwise(months) if b != a + 1]
    if gaps:
        y, m = divmod(gaps[0][0], 12)
        raise ValueError(f"months missing or out of order after {y}-{m + 1:02d}")
    if (s <= 0).any():
        raise ValueError("values must be positive")
    return s


def questions(df: pd.DataFrame) -> pd.DataFrame:
    return QUESTIONS.validate(df)


def daily(df: pd.DataFrame) -> pd.DataFrame:
    return DAILY.validate(df)


def cpi_long(df: pd.DataFrame) -> pd.DataFrame:
    return CPI_LONG.validate(df)


__all__ = ["CPI_LONG", "DAILY", "QUESTIONS", "cpi_long", "daily", "pa", "questions"]
