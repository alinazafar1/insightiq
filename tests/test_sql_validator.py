"""Tests for the SQL validator and the semantic layer's allow-list.

These tests need no database: the validator only reads SQL text.
"""

import pytest
import sqlglot

from src.analytics.semantic_layer import OLIST_MODEL
from src.analytics.sql_validator import UnsafeQueryError, validate_sql

# ---------- Queries that must be ALLOWED ----------

SAFE_QUERIES = [
    "SELECT order_status, COUNT(*) AS n FROM orders GROUP BY order_status",
    "select c.customer_state, count(distinct c.customer_unique_id) from customers c "
    "join orders o on o.customer_id = c.customer_id group by 1 order by 2 desc",
    "WITH monthly AS (SELECT date_trunc('month', order_purchase_timestamp) AS month, COUNT(*) AS n "
    "FROM orders GROUP BY 1) SELECT * FROM monthly ORDER BY month",
    "SELECT order_status FROM orders UNION SELECT payment_type FROM order_payments",
    "SELECT order_id FROM orders WHERE order_id IN (SELECT order_id FROM order_items WHERE price > 100)",
    "SELECT ROUND(AVG(review_score), 2) FROM order_reviews",
    # Regression: AND / OR / NOT / EXISTS were wrongly blocked as "functions".
    "SELECT order_id FROM orders WHERE order_status = 'delivered' AND order_approved_at IS NOT NULL "
    "OR NOT order_status IN ('canceled', 'unavailable')",
    "SELECT order_id FROM orders o WHERE EXISTS (SELECT 1 FROM order_items i WHERE i.order_id = o.order_id "
    "AND i.price BETWEEN 10 AND 100)",
]


@pytest.mark.parametrize("sql", SAFE_QUERIES)
def test_safe_queries_are_allowed(sql):
    result = validate_sql(sql)
    assert result.sql.upper().startswith(("SELECT", "WITH"))


# ---------- Queries that must be BLOCKED (with the right reason) ----------

ATTACKS = [
    ("", "empty"),
    ("   ", "empty"),
    ("DROP TABLE orders", "Only SELECT"),
    ("dRoP tAbLe orders", "Only SELECT"),
    ("DELETE FROM orders", "Only SELECT"),
    ("UPDATE orders SET order_status = 'x'", "Only SELECT"),
    ("INSERT INTO orders VALUES ('x')", "Only SELECT"),
    ("CREATE TABLE t AS SELECT * FROM orders", "Only SELECT"),
    ("COPY orders TO 'stolen.csv'", "Only SELECT"),
    ("ATTACH 'other.db'", "Only SELECT"),
    ("PRAGMA version", "Only SELECT"),
    ("SELEC * FRM orders", "Only SELECT"),
    ("SELECT 1; DELETE FROM orders", "Exactly one statement"),
    ("SELECT * FROM orders; SELECT * FROM customers", "Exactly one statement"),
    ("SELECT * FROM geolocation", "not available"),
    ("SELECT * FROM secret_table", "not available"),
    ("SELECT * FROM read_csv('C:/secret.csv')", "files or table functions"),
    ("SELECT * FROM 'C:/secret.csv'", "not available"),
    ("SELECT * FROM information_schema.tables", "Schema-qualified"),
    ("SELECT getenv('HOME') FROM orders", "Function 'getenv'"),
    ("SELECT read_text('C:/x.txt') FROM orders", "Function 'read_text'"),
    ("SELECT * INTO copy_of_orders FROM orders", "not available"),
    ("WITH geolocation AS (SELECT 1 AS x) SELECT * FROM geolocation", "reuse a table name"),
    ("SELECT review_comment_message FROM order_reviews", "Column check failed"),
    ("SELECT o.secret_column FROM orders o", "Column check failed"),
    ("SELECT * FROM orders LIMIT (SELECT 5)", "plain whole number"),
    ("SELECT 1", "at least one allowed table"),
]


@pytest.mark.parametrize("sql, reason", ATTACKS)
def test_unsafe_queries_are_blocked(sql, reason):
    with pytest.raises(UnsafeQueryError, match=reason):
        validate_sql(sql)


def test_very_long_query_is_blocked():
    sql = "SELECT order_id FROM orders WHERE " + " OR ".join(["order_id = 'x'"] * 500)
    with pytest.raises(UnsafeQueryError, match="longer than"):
        validate_sql(sql)


# ---------- Row limit ----------


def _limit_of(sql: str) -> int:
    return int(sqlglot.parse_one(sql, read="duckdb").args["limit"].expression.this)


def test_limit_is_added_when_missing():
    result = validate_sql("SELECT order_id FROM orders", max_rows=1000)
    assert result.row_limit == 1000
    assert _limit_of(result.sql) == 1000


def test_too_large_limit_is_reduced():
    result = validate_sql("SELECT order_id FROM orders LIMIT 50000", max_rows=1000)
    assert result.row_limit == 1000
    assert _limit_of(result.sql) == 1000


def test_small_limit_is_kept():
    result = validate_sql("SELECT order_id FROM orders LIMIT 5", max_rows=1000)
    assert result.row_limit == 5
    assert _limit_of(result.sql) == 5


def test_union_is_wrapped_with_limit():
    result = validate_sql("SELECT order_status FROM orders UNION SELECT payment_type FROM order_payments", max_rows=10)
    assert _limit_of(result.sql) == 10


# ---------- What actually runs ----------


def test_select_star_expands_to_allowed_columns_only():
    result = validate_sql("SELECT * FROM order_reviews")
    assert "review_score" in result.sql
    assert "review_comment_message" not in result.sql
    assert "*" not in result.sql


def test_tables_used_are_reported():
    result = validate_sql("SELECT o.order_id FROM orders o JOIN order_items i ON i.order_id = o.order_id")
    assert result.tables == {"orders", "order_items"}


def test_validated_sql_passes_validation_again():
    """Regression guard: our own rewritten SQL must itself be accepted."""
    first = validate_sql(SAFE_QUERIES[1])
    second = validate_sql(first.sql)
    assert second.sql == first.sql


# ---------- Semantic layer allow-list ----------


def test_untrusted_and_risky_data_is_not_allowed():
    allowed = OLIST_MODEL.allowed_columns()
    assert "geolocation" not in allowed
    assert "review_comment_message" not in allowed["order_reviews"]
    assert "review_comment_title" not in allowed["order_reviews"]


def test_every_join_column_is_an_allowed_column():
    allowed = OLIST_MODEL.allowed_columns()
    for rel in OLIST_MODEL.relationships:
        assert rel.many_column in allowed[rel.many_table]
        assert rel.one_column in allowed[rel.one_table]


def test_items_and_payments_have_no_direct_join():
    assert OLIST_MODEL.relationship_between("order_items", "order_payments") is None
    assert OLIST_MODEL.relationship_between("orders", "order_items") is not None
