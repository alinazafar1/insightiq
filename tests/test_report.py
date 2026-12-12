"""Tests for the downloadable Overview report, on the mini database."""

from datetime import datetime

import pandas as pd

from src.analytics.report import build_overview_report, md_table, md_text, report_file_name

FIXED_TIME = datetime(2026, 1, 2, 3, 4)


def test_report_shows_the_same_kpis_as_the_dashboard(olist_db):
    report = build_overview_report(db_path=olist_db, created=FIXED_TIME)
    assert "# InsightIQ Overview report: All years" in report
    assert "Created: 2026-01-02 03:04" in report
    assert "| Revenue | 69.98 |" in report  # same hand-checked values as test_kpis.py
    assert "| Orders | 3 |" in report
    assert "| Average review score | 3.50 / 5 |" in report


def test_report_includes_every_chart_and_its_sql(olist_db):
    report = build_overview_report(db_path=olist_db, created=FIXED_TIME)
    for title in ("Revenue over time", "Top product categories by revenue", "Customers by state", "Payment methods"):
        assert f"## {title}" in report
    assert report.count("```sql") == 4


def test_partly_covered_year_is_flagged(olist_db):
    report = build_overview_report(2018, db_path=olist_db, created=FIXED_TIME)
    assert "only partly covered" in report
    assert "| Late deliveries | No data |" in report  # nothing delivered in 2018: "No data", never 0%


def test_year_without_orders_says_so_and_invents_nothing(olist_db):
    report = build_overview_report(2016, db_path=olist_db, created=FIXED_TIME)
    assert "There are no orders in 2016" in report
    assert "## Headline numbers" not in report


def test_text_from_the_data_cannot_add_links_or_break_tables():
    unsafe = "[click me](http://evil.example) | <script>"
    safe = md_text(unsafe)
    assert "\\[click me\\]" in safe and "\\|" in safe and "\\<script\\>" in safe
    assert md_text("two\nlines") == "two lines"


def test_long_tables_are_cut_and_say_so():
    table = md_table(pd.DataFrame({"month": range(30), "revenue": [1.5] * 30}))
    rows = [line for line in table.splitlines() if line.startswith("| ")]
    assert len(rows) == 1 + 24  # header plus the first 24 data rows
    assert "Showing the first 24 of 30 rows" in table


def test_file_names():
    assert report_file_name(None) == "insightiq_overview_all_years.md"
    assert report_file_name(2018) == "insightiq_overview_2018.md"
    