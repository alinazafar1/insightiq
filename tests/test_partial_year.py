"""The AI Analyst warns when a question is about a year the data only partly covers."""

import pytest

from src.analytics.demo_data import build_demo_database
from src.analytics.kpis import partial_year_note


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("demo") / "demo.duckdb"
    build_demo_database(path, scale=0.05)
    return path


def test_no_year_means_no_warning(olist_db):
    assert partial_year_note(None, db_path=olist_db) is None


def test_a_year_with_one_month_of_orders_is_flagged(olist_db):
    # The mini test database has a single order in 2017 (October).
    note = partial_year_note(2017, db_path=olist_db)
    assert note.startswith("2017 is only partly covered")
    assert "1 month (Oct 2017 to Oct 2017)" in note


def test_partly_covered_years_in_the_demo_data(demo_db):
    assert "3 months (Sep 2016 to Dec 2016)" in partial_year_note(2016, db_path=demo_db)
    assert "10 months (Jan 2018 to Oct 2018)" in partial_year_note(2018, db_path=demo_db)


def test_a_full_year_gets_no_warning(demo_db):
    assert partial_year_note(2017, db_path=demo_db) is None
