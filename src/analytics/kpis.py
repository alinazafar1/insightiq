"""Headline numbers (KPIs) for the Overview dashboard.

Each KPI is one small, readable SQL query that goes through the same validator
and read-only runner as everything else. Definitions match the AI Analyst
(tests check this), so the same number never shows two different values.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import config
from src.analytics.nl_to_sql import DATA_YEARS, EXCLUDED_STATUSES, Params, SqlPlan, plan_for
from src.analytics.query_runner import run_query


@dataclass(frozen=True)
class Kpi:
    key: str
    label: str
    value: float | None  # None when there is no data (e.g. no reviews that year)
    kind: str  # "money", "count", "percent" or "score": tells the page how to format it
    definition: str  # shown as help text, so nobody has to guess what was counted


def _year_filter(year: int | None, alias: str = "o", first: bool = True) -> str:
    if year is None:
        return ""
    if year not in DATA_YEARS:  # only known years ever reach the SQL
        raise ValueError(f"Year must be one of {sorted(DATA_YEARS)}.")
    return f"{'WHERE' if first else 'AND'} year({alias}.order_purchase_timestamp) = {int(year)}"


def kpi_queries(year: int | None = None) -> dict[str, str]:
    """One SQL query per KPI. Each returns a single value."""
    real_sales = f"WHERE o.order_status NOT IN {EXCLUDED_STATUSES} {_year_filter(year, first=False)}"
    late = "CAST(o.order_delivered_customer_date AS DATE) > CAST(o.order_estimated_delivery_date AS DATE)"
    return {
        "revenue": (
            f"SELECT ROUND(SUM(i.price), 2) FROM order_items i JOIN orders o ON o.order_id = i.order_id {real_sales}"
        ),
        "orders": f"SELECT COUNT(*) FROM orders o {_year_filter(year)}",
        "customers": (
            "SELECT COUNT(DISTINCT c.customer_unique_id) FROM orders o "
            f"JOIN customers c ON c.customer_id = o.customer_id {_year_filter(year)}"
        ),
        "average_order_value": (
            "WITH order_totals AS (SELECT i.order_id, SUM(i.price + i.freight_value) AS order_value "
            f"FROM order_items i JOIN orders o ON o.order_id = i.order_id {real_sales} GROUP BY i.order_id) "
            "SELECT ROUND(AVG(order_value), 2) FROM order_totals"
        ),
        "late_delivery_pct": (
            f"SELECT ROUND(100.0 * COUNT_IF({late}) / COUNT(*), 2) FROM orders o "
            f"WHERE o.order_delivered_customer_date IS NOT NULL {_year_filter(year, first=False)}"
        ),
        "average_review_score": (
            "SELECT ROUND(AVG(r.review_score), 2) FROM order_reviews r "
            f"JOIN orders o ON o.order_id = r.order_id {_year_filter(year)}"
        ),
    }


KPI_INFO = {
    # key: (label, kind, definition)
    "revenue": (
        "Revenue",
        "money",
        "Sum of item prices (excluding freight); canceled and unavailable orders are excluded.",
    ),
    "orders": ("Orders", "count", "All orders placed, in any status."),
    "customers": ("Customers", "count", "Distinct real customers (customer_unique_id) who placed an order."),
    "average_order_value": (
        "Average order value",
        "money",
        "Items plus freight per order, averaged over real sales (not canceled or unavailable).",
    ),
    "late_delivery_pct": (
        "Late deliveries",
        "percent",
        "Share of delivered orders that arrived after the promised date.",
    ),
    "average_review_score": ("Average review score", "score", "Average of 1 to 5 star reviews."),
}


def calculate_kpis(year: int | None = None, db_path: Path = config.ANALYTICS_DB_PATH) -> list[Kpi]:
    kpis = []
    for key, sql in kpi_queries(year).items():
        value = run_query(sql, db_path=db_path).df.iloc[0, 0]
        label, kind, definition = KPI_INFO[key]
        kpis.append(Kpi(key, label, None if value is None or value != value else float(value), kind, definition))
    return kpis


@dataclass(frozen=True)
class Coverage:
    first_month: str | None  # e.g. "Jan 2018"; None when there are no orders
    last_month: str | None
    months_with_orders: int


def data_coverage(year: int | None = None, db_path: Path = config.ANALYTICS_DB_PATH) -> Coverage:
    """Which months the data really covers, so a partly covered year is never mistaken for a full one."""
    month = "date_trunc('month', o.order_purchase_timestamp)"
    sql = f"SELECT MIN({month}), MAX({month}), COUNT(DISTINCT {month}) FROM orders o {_year_filter(year)}"
    first, last, months = run_query(sql, db_path=db_path).df.iloc[0]
    if not months:
        return Coverage(None, None, 0)
    return Coverage(f"{first:%b %Y}", f"{last:%b %Y}", int(months))


def partial_year_note(year: int | None, db_path: Path = config.ANALYTICS_DB_PATH) -> str | None:
    """A warning when a year has orders in fewer than 12 months, or None when no warning is needed."""
    if year is None:
        return None
    coverage = data_coverage(year, db_path=db_path)
    if coverage.months_with_orders == 0 or coverage.months_with_orders >= 12:
        return None
    months = coverage.months_with_orders
    unit = "month" if months == 1 else "months"
    return (
        f"{year} is only partly covered: the data has orders in {months} {unit} "
        f"({coverage.first_month} to {coverage.last_month}), so its totals are not a full year. "
        "Compare it with other years with care."
    )


DASHBOARD_CHARTS = ("revenue_over_time", "top_categories", "customers_by_state", "payment_types")


def dashboard_plans(year: int | None = None) -> list[SqlPlan]:
    """The Overview charts, built from the same checked plans the AI Analyst uses."""
    return [plan_for(name, Params(year=year)) for name in DASHBOARD_CHARTS]


def format_kpi(kpi: Kpi) -> str:
    if kpi.value is None:
        return "No data"
    if kpi.kind == "money":
        return f"{kpi.value:,.2f}"
    if kpi.kind == "percent":
        return f"{kpi.value:.1f}%"
    if kpi.kind == "score":
        return f"{kpi.value:.2f} / 5"
    return f"{kpi.value:,.0f}"


if __name__ == "__main__":
    import sys

    chosen = int(sys.argv[1]) if len(sys.argv) > 1 else None
    print(f"KPIs for {chosen or 'all years'}:")
    for k in calculate_kpis(chosen):
        print(f"  {k.label:<22} {format_kpi(k)}")
