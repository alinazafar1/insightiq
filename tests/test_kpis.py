"""KPI tests on the mini Olist database, where every number can be worked out by hand.

Mini data: o1 delivered (u1, 2017), o2 shipped (u1, 2018), o3 canceled (u2, 2018).
"""

import pytest

from src.analytics.kpis import Kpi, calculate_kpis, format_kpi, kpi_queries
from src.analytics.nl_to_sql import plan_question
from src.analytics.query_runner import run_query
from src.analytics.sql_validator import validate_sql


def values(kpis: list[Kpi]) -> dict[str, float | None]:
    return {k.key: k.value for k in kpis}


def test_all_years_by_hand(olist_db):
    assert values(calculate_kpis(db_path=olist_db)) == {
        "revenue": pytest.approx(69.98),  # 29.99 + 10.00 + 29.99; canceled o3 (999.00) left out
        "orders": 3,  # every status counts as an order
        "customers": 2,  # u1 (two orders) and u2
        "average_order_value": pytest.approx(46.90),  # (48.71 + 45.09) / 2, items + freight
        "late_delivery_pct": 0.0,  # o1 arrived before the promised date
        "average_review_score": pytest.approx(3.5),  # (5 + 2) / 2
    }


def test_one_year_by_hand(olist_db):
    assert values(calculate_kpis(2018, db_path=olist_db)) == {
        "revenue": pytest.approx(29.99),  # only o2; o3 is canceled
        "orders": 2,
        "customers": 2,
        "average_order_value": pytest.approx(45.09),
        "late_delivery_pct": None,  # nothing was delivered in 2018: "no data", not 0%
        "average_review_score": pytest.approx(2.0),
    }


def test_a_year_without_data_says_no_data_instead_of_zero(olist_db):
    kpis = {k.key: k for k in calculate_kpis(2016, db_path=olist_db)}
    assert kpis["orders"].value == 0  # counting nothing really is 0
    assert format_kpi(kpis["revenue"]) == "No data"
    assert format_kpi(kpis["average_review_score"]) == "No data"


def test_unknown_years_never_reach_the_sql():
    with pytest.raises(ValueError, match="Year must be one of"):
        kpi_queries(1999)


@pytest.mark.parametrize("year", [None, 2016, 2017, 2018])
def test_every_kpi_query_passes_the_validator(year):
    for sql in kpi_queries(year).values():
        validate_sql(sql)


def test_kpis_match_the_ai_analyst(olist_db):
    kpis = values(calculate_kpis(db_path=olist_db))
    aov = run_query(plan_question("What is the average order value?").sql, db_path=olist_db).df
    late = run_query(plan_question("What percentage of deliveries are late?").sql, db_path=olist_db).df
    assert kpis["average_order_value"] == pytest.approx(aov["average_order_value"].iloc[0])
    assert kpis["late_delivery_pct"] == pytest.approx(late["late_pct"].iloc[0])


def test_every_kpi_explains_what_it_counts(olist_db):
    for kpi in calculate_kpis(db_path=olist_db):
        assert len(kpi.definition) > 20


@pytest.mark.parametrize(
    "kind, value, shown",
    [
        ("money", 13494400.738, "13,494,400.74"),
        ("count", 99441.0, "99,441"),
        ("percent", 6.789, "6.8%"),
        ("score", 4.0864, "4.09 / 5"),
        ("money", None, "No data"),
    ],
)
def test_kpi_formatting(kind, value, shown):
    assert format_kpi(Kpi("k", "K", value, kind, "definition")) == shown
