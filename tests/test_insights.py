"""Tests for the insight generator: correct numbers, honest cautions, no made-up findings."""

import pandas as pd
import pytest

from src.analytics.insights import (
    generate_insights,
    is_additive,
    ranking_insights,
    sample_size_cautions,
    single_row_insights,
    trend_insights,
)
from src.analytics.nl_to_sql import SqlPlan, plan_question
from src.analytics.query_runner import run_query


def texts(insights):
    return [i.text for i in insights]


def monthly(values, start="2017-01-01"):
    return pd.DataFrame({"period": pd.date_range(start, periods=len(values), freq="MS"), "orders": values})


# ---------- Trends ----------


def test_trend_reports_change_and_peak():
    found = texts(trend_insights(monthly([100, 150, 300, 200]), "period", "orders"))
    assert found[0] == "Orders rose from 100 in Jan 2017 to 200 in Apr 2017 (+100.0%)."
    assert found[1] == "Highest orders: 300 in Mar 2017."


def test_incomplete_edge_periods_are_left_out_and_reported():
    # Like Olist: a tiny first month and a tiny last month.
    df = monthly([4, 1000, 1200, 1500, 1400, 16])
    found = trend_insights(df, "period", "orders")
    assert found[0].text.startswith("Orders rose from 1,000 in Feb 2017 to 1,400 in May 2017")
    caution = found[-1]
    assert caution.kind == "caution"
    assert "Jan 2017 (4)" in caution.text and "Jun 2017 (16)" in caution.text


def test_at_least_two_periods_are_kept_for_the_comparison():
    found = texts(trend_insights(monthly([5, 1000, 1200, 3]), "period", "orders"))
    assert found[0] == "Orders rose from 1,000 in Feb 2017 to 1,200 in Mar 2017 (+20.0%)."


def test_too_few_periods_give_no_trend():
    assert trend_insights(monthly([10, 20]), "period", "orders") == []


def test_yearly_periods_are_labelled_by_year():
    df = pd.DataFrame(
        {"period": pd.to_datetime(["2016-01-01", "2017-01-01", "2018-01-01"]), "orders": [300, 45000, 54000]}
    )
    found = texts(trend_insights(df, "period", "orders", grain="year"))
    # 2016 is tiny (partial year) -> left out, instead of reporting "+17,900%".
    assert found[0] == "Orders rose from 45,000 in 2017 to 54,000 in 2018 (+20.0%)."
    assert any("2016 (300)" in text for text in found)
    assert "partly covered year" in found[-1]


# ---------- Rankings ----------


def test_additive_ranking_gives_share_and_gap():
    df = pd.DataFrame({"state": ["SP", "RJ", "MG", "RS", "PR"], "customers": [400, 100, 50, 30, 20]})
    found = texts(ranking_insights(df, "state", "customers"))
    assert found[0] == "SP leads with 400 (66.7% of the 5 shown)."
    assert found[1] == "That is 4.0 times the next highest, RJ (100)."
    assert found[2] == "The top 3 make up 91.7% of the 5 shown."


def test_small_gap_is_described_as_percentage():
    df = pd.DataFrame({"category": ["a", "b"], "revenue": [110.0, 100.0]})
    assert "10.0% more than the next highest, b" in texts(ranking_insights(df, "category", "revenue"))[1]


def test_averages_are_never_given_a_share_of_total():
    df = pd.DataFrame({"state": ["RR", "SP", "AP"], "avg_delivery_days": [29.3, 8.7, 27.2]})
    found = texts(ranking_insights(df, "state", "avg_delivery_days"))
    assert found == ["Highest avg delivery days: RR (29.30); lowest of the 3 shown: SP (8.70)."]
    assert "%" not in found[0]


@pytest.mark.parametrize(
    "column, additive",
    [
        ("revenue", True),
        ("orders", True),
        ("avg_delivery_days", False),
        ("average_order_value", False),
        ("median_order_value", False),
        ("pct_of_orders", False),
    ],
)
def test_additive_columns(column, additive):
    assert is_additive(column) is additive


# ---------- Cautions ----------


def test_small_samples_are_flagged_for_averages():
    df = pd.DataFrame({"state": ["SP", "RR"], "avg_delivery_days": [8.7, 29.3], "delivered_orders": [40000, 41]})
    found = sample_size_cautions(df, "state", "avg_delivery_days")
    assert len(found) == 1 and "RR (41)" in found[0].text and "SP" not in found[0].text


def test_plain_counts_are_not_flagged_as_small_samples():
    df = pd.DataFrame({"order_status": ["delivered", "approved"], "orders": [96478, 2]})
    assert sample_size_cautions(df, "order_status", "orders") == []


def test_skewed_average_is_explained():
    df = pd.DataFrame({"orders": [98199], "average_order_value": [160.24], "median_order_value": [105.28]})
    found = texts(single_row_insights(df))
    assert found and "52% higher than the median" in found[0]


def test_similar_average_and_median_say_nothing():
    df = pd.DataFrame({"average_order_value": [102.0], "median_order_value": [100.0]})
    assert single_row_insights(df) == []


# ---------- Whole pipeline ----------


def test_empty_result_gives_no_insights():
    plan = plan_question("top categories")
    assert generate_insights(plan, pd.DataFrame(columns=["category", "revenue"])) == []


def test_every_intent_runs_on_the_mini_database(olist_db):
    """No crash for any question type, and every insight is plain text."""
    for question in [
        "revenue per month",
        "orders per year",
        "order status",
        "top categories",
        "top sellers",
        "customers by state",
        "orders by state",
        "payment types",
        "review scores",
        "late deliveries",
        "delivery time by state",
        "average order value",
        "repeat customers",
    ]:
        plan = plan_question(question)
        assert isinstance(plan, SqlPlan)
        for insight in generate_insights(plan, run_query(plan.sql, db_path=olist_db).df):
            assert insight.kind in {"trend", "ranking", "distribution", "caution"}
            assert isinstance(insight.text, str) and insight.text
