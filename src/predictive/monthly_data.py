"""Monthly revenue series for forecasting, prepared honestly.

A forecast is only as good as the history it learns from, so before any model
runs we check the series:
- incomplete first/last months are left out (same rule as the AI Analyst insights),
- no month may be missing in the middle (we never invent a value for it),
- there must be enough months to learn from and to test on.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

import config
from src.analytics.insights import trim_partial_periods
from src.analytics.nl_to_sql import EXCLUDED_STATUSES
from src.analytics.query_runner import run_query

MIN_MONTHS = 12  # at least a year of complete months

# Same definition of revenue as the AI Analyst: item prices, real sales only.
MONTHLY_REVENUE_SQL = (
    "SELECT date_trunc('month', o.order_purchase_timestamp) AS month, ROUND(SUM(i.price), 2) AS revenue "
    "FROM order_items i JOIN orders o ON o.order_id = i.order_id "
    f"WHERE o.order_status NOT IN {EXCLUDED_STATUSES} "
    "GROUP BY 1 ORDER BY 1"
)


class ForecastDataError(Exception):
    """The history is not good enough to forecast from (the message says why)."""


@dataclass(frozen=True)
class MonthlySeries:
    values: pd.Series  # revenue per month, indexed by the first day of each month
    left_out: tuple[str, ...]  # months dropped as probably incomplete, e.g. "Sep 2016"


def prepare_monthly(df: pd.DataFrame, x: str = "month", y: str = "revenue") -> MonthlySeries:
    """Turn query rows into a checked, gap-free monthly series."""
    data = df[[x, y]].dropna().sort_values(x).reset_index(drop=True)
    data[x] = pd.to_datetime(data[x])
    data, dropped = trim_partial_periods(data, y)

    series = pd.Series(data[y].to_numpy(dtype=float), index=pd.DatetimeIndex(data[x]), name=y)
    expected = pd.date_range(series.index.min(), series.index.max(), freq="MS")
    missing = expected.difference(series.index)
    if len(missing):
        months = ", ".join(m.strftime("%b %Y") for m in missing)
        raise ForecastDataError(f"These months have no data, so the history has gaps: {months}.")
    if len(series) < MIN_MONTHS:
        raise ForecastDataError(
            f"Only {len(series)} complete months of history; at least {MIN_MONTHS} are needed to forecast."
        )
    return MonthlySeries(
        values=series.asfreq("MS"),
        left_out=tuple(row[x].strftime("%b %Y") for row in sorted(dropped, key=lambda r: r[x])),
    )


def load_monthly_revenue(db_path: Path = config.ANALYTICS_DB_PATH) -> MonthlySeries:
    result = run_query(MONTHLY_REVENUE_SQL, db_path=db_path)
    return prepare_monthly(result.df)


if __name__ == "__main__":
    monthly = load_monthly_revenue()
    s = monthly.values
    print(f"Complete months used: {len(s)} ({s.index[0]:%b %Y} to {s.index[-1]:%b %Y})")
    print("Left out as probably incomplete:", ", ".join(monthly.left_out) or "none")
    print(f"First month: {s.iloc[0]:,.2f} | last month: {s.iloc[-1]:,.2f} | median: {s.median():,.2f}")
