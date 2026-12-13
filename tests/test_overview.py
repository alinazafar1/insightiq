"""Tests for what the Overview dashboard relies on: direct plans and data coverage."""

import pytest

from src.analytics.kpis import DASHBOARD_CHARTS, dashboard_plans, data_coverage
from src.analytics.nl_to_sql import Params, plan_for
from src.analytics.query_runner import run_query
from src.analytics.sql_validator import validate_sql


def test_unknown_intent_is_refused():
    with pytest.raises(ValueError, match="Unknown intent"):
        plan_for("drop_everything")


def test_unknown_year_is_refused():
    with pytest.raises(ValueError, match="Year must be one of"):
        plan_for("revenue_over_time", Params(year=1999))


def test_a_year_is_stated_as_an_assumption():
    plan = plan_for("revenue_over_time", Params(year=2018))
    assert "Only orders purchased in 2018." in plan.assumptions
    assert "2018" in plan.sql


@pytest.mark.parametrize("year", [None, 2016, 2017, 2018])
def test_every_dashboard_chart_passes_the_validator(year):
    plans = dashboard_plans(year)
    assert [p.intent for p in plans] == list(DASHBOARD_CHARTS)
    for plan in plans:
        validate_sql(plan.sql)  # raises if anything unsafe slipped in


def test_dashboard_charts_run_on_the_mini_database(olist_db):
    for plan in dashboard_plans():
        assert not run_query(plan.sql, db_path=olist_db).df.empty


def test_coverage_all_years(olist_db):
    coverage = data_coverage(db_path=olist_db)
    assert (coverage.first_month, coverage.last_month) == ("Oct 2017", "Feb 2018")
    assert coverage.months_with_orders == 3


def test_coverage_of_a_year_without_orders(olist_db):
    coverage = data_coverage(2016, db_path=olist_db)
    assert (coverage.first_month, coverage.last_month, coverage.months_with_orders) == (None, None, 0)
