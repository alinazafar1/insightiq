"""Downloadable Overview report (Markdown).

The report only contains numbers that were really calculated by the checked,
read-only SQL, plus the SQL itself, so anyone can check where a number came from.
Text that comes from the data (category names, states) is escaped, so it can never
break the report's layout or add links.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

import config
from src.analytics.demo_data import is_demo_database
from src.analytics.insights import generate_insights
from src.analytics.kpis import calculate_kpis, dashboard_plans, data_coverage, format_kpi
from src.analytics.query_runner import run_query

MAX_TABLE_ROWS = 24  # enough for every month in the data; longer tables are cut and say so
REAL_SOURCE = "Olist Brazilian E-Commerce public dataset (Kaggle, CC BY-NC-SA 4.0)."
DEMO_SOURCE = (
    "SYNTHETIC demo data in the shape of the Olist dataset. The numbers are made up, not real business results."
)
MARKDOWN_SPECIALS = "\\`*_[]<>|#"


def md_text(value: object) -> str:
    """Make any value safe inside a Markdown line or table cell."""
    text = " ".join(str(value).split())  # no line breaks that could start a new block
    return "".join(f"\\{ch}" if ch in MARKDOWN_SPECIALS else ch for ch in text)


def _cell(value: object) -> str:
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return "No data"
    if isinstance(value, pd.Timestamp):
        return f"{value:%b %Y}"
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, int):
        return f"{value:,}"
    return md_text(value)


def md_table(df: pd.DataFrame) -> str:
    """A plain Markdown table (no extra library needed)."""
    shown = df.head(MAX_TABLE_ROWS)
    header = "| " + " | ".join(md_text(c.replace("_", " ").capitalize()) for c in shown.columns) + " |"
    divider = "|" + "---|" * len(shown.columns)
    rows = ["| " + " | ".join(_cell(v) for v in row) + " |" for row in shown.astype(object).itertuples(index=False)]
    note = [f"\n_Showing the first {MAX_TABLE_ROWS} of {len(df)} rows._"] if len(df) > MAX_TABLE_ROWS else []
    return "\n".join([header, divider, *rows, *note])


def build_overview_report(
    year: int | None = None,
    db_path: Path = config.ANALYTICS_DB_PATH,
    created: datetime | None = None,
) -> str:
    """The Overview page as a Markdown report: KPIs with definitions, coverage, chart data and SQL."""
    period = str(year) if year is not None else "All years"
    created = created or datetime.now()
    coverage = data_coverage(year, db_path=db_path)

    lines = [
        f"# InsightIQ Overview report: {period}",
        "",
        f"Created: {created:%Y-%m-%d %H:%M}  ",
        f"Source: {DEMO_SOURCE if is_demo_database(db_path) else REAL_SOURCE}",
        "",
    ]
    if coverage.months_with_orders == 0:
        lines.append(f"There are no orders in {period}, so there is nothing to report.")
        return "\n".join(lines) + "\n"

    lines.append(
        f"Data covers orders from {coverage.first_month} to {coverage.last_month} "
        f"({coverage.months_with_orders} months with orders)."
    )
    if year is not None and coverage.months_with_orders < 12:
        lines.append(
            f"\n> **Warning:** {period} is only partly covered, so its totals are not a full year. "
            "Compare it with other years with care."
        )

    lines += ["", "## Headline numbers", "", "| KPI | Value | What it counts |", "|---|---|---|"]
    for kpi in calculate_kpis(year, db_path=db_path):
        lines.append(f"| {kpi.label} | {format_kpi(kpi)} | {md_text(kpi.definition)} |")

    for plan in dashboard_plans(year):
        df = run_query(plan.sql, db_path=db_path).df
        lines += ["", f"## {plan.title}", ""]
        if df.empty:
            lines.append("No rows for this period.")
            continue
        lines.append(md_table(df))
        insights = generate_insights(plan, df)
        if insights:
            lines += ["", "**What the data shows:**", ""]
            lines += [f"- {md_text(i.text)}" for i in insights]
        lines += ["", "<details><summary>SQL used</summary>", "", "```sql", plan.sql, "```", "", "</details>"]

    lines += [
        "",
        "---",
        "All numbers were calculated by read-only, validated SQL on the local database. "
        "No number in this report was written by an AI model.",
    ]
    return "\n".join(lines) + "\n"


def report_file_name(year: int | None) -> str:
    return f"insightiq_overview_{year or 'all_years'}.md"


if __name__ == "__main__":
    import sys

    chosen = int(sys.argv[1]) if len(sys.argv) > 1 else None
    out = config.PROJECT_ROOT / "reports" / report_file_name(chosen)
    out.write_text(build_overview_report(chosen), encoding="utf-8")
    print(f"Report saved to {out}")
