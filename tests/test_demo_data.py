"""Tests for the synthetic demo database used by the online demo."""

import duckdb
import pytest

from src.analytics.demo_data import (
    MARKER_TABLE,
    build_demo_database,
    ensure_analytics_database,
    generate_demo_tables,
    is_demo_database,
)
from src.analytics.kpis import calculate_kpis
from src.analytics.semantic_layer import OLIST_MODEL, check_model_against_database

SMALL = 0.05  # a small demo is enough for tests and builds in well under a second


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("demo") / "demo.duckdb"
    build_demo_database(path, scale=SMALL)
    return path


def test_same_seed_gives_the_same_data():
    assert generate_demo_tables(seed=1, scale=SMALL) == generate_demo_tables(seed=1, scale=SMALL)
    assert generate_demo_tables(seed=1, scale=SMALL) != generate_demo_tables(seed=2, scale=SMALL)


def test_demo_has_every_table_and_column_the_app_may_query(demo_db):
    with duckdb.connect(str(demo_db), read_only=True) as con:
        assert check_model_against_database(OLIST_MODEL, con) == []


def test_demo_database_is_marked_and_a_real_one_is_not(demo_db, olist_db):
    assert is_demo_database(demo_db)
    assert not is_demo_database(olist_db)  # the tiny "real-shaped" test database has no marker


def test_marker_table_cannot_be_queried_by_the_app():
    assert MARKER_TABLE not in OLIST_MODEL.allowed_columns()


def test_payments_match_items_so_revenue_numbers_agree(demo_db):
    # Paid amount per order = item prices + freight (no fan-out, no invented gaps).
    sql = """
        WITH items AS (SELECT order_id, SUM(price + freight_value) AS goods FROM order_items GROUP BY order_id),
             paid AS (SELECT order_id, SUM(payment_value) AS paid FROM order_payments GROUP BY order_id)
        SELECT COUNT(*) FROM items JOIN paid USING (order_id) WHERE ABS(goods - paid) > 0.02
    """
    with duckdb.connect(str(demo_db), read_only=True) as con:
        assert con.execute(sql).fetchall()[0][0] == 0


def test_kpis_look_like_an_online_shop(demo_db):
    kpis = {kpi.label: kpi.value for kpi in calculate_kpis(db_path=demo_db)}
    assert kpis["Orders"] > 1000
    assert 1 <= kpis["Average review score"] <= 5
    assert 2 < kpis["Late deliveries"] < 20  # a percentage: some, but not most, orders are late


def test_ensure_never_replaces_an_existing_database(olist_db):
    before = olist_db.read_bytes()
    assert ensure_analytics_database(olist_db) is False
    assert olist_db.read_bytes() == before


def test_ensure_builds_a_demo_when_there_is_no_database(tmp_path):
    target = tmp_path / "processed" / "olist.duckdb"
    assert ensure_analytics_database(target, scale=SMALL) is True
    assert target.is_file()
    assert not list(target.parent.glob("*building*"))  # no half-built files left behind
