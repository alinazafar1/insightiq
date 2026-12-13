"""Shared test fixtures.

`olist_db` builds a TINY Olist-shaped database (a few rows per table) so the
analytics code can be tested on any machine, without the real Kaggle files.
The rows are chosen so that every expected answer can be worked out by hand.
"""

import csv
from pathlib import Path

import pytest

from src.analytics.database import build_olist_database

MINI_OLIST = {
    "olist_customers_dataset.csv": (
        ["customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city", "customer_state"],
        [
            ["c1", "u1", "01037", "sao paulo", "SP"],  # person u1, first order
            ["c2", "u1", "14409", "franca", "SP"],  # person u1 again -> repeat customer
            ["c3", "u2", "22790", "rio de janeiro", "RJ"],
        ],
    ),
    "olist_geolocation_dataset.csv": (
        ["geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng", "geolocation_city", "geolocation_state"],
        [["01037", "-23.54", "-46.63", "sao paulo", "SP"], ["01037", "-23.55", "-46.64", "sao paulo", "SP"]],
    ),
    "olist_orders_dataset.csv": (
        [
            "order_id",
            "customer_id",
            "order_status",
            "order_purchase_timestamp",
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
            "order_estimated_delivery_date",
        ],
        [
            # o1: delivered after 8 days, before the estimate (not late)
            [
                "o1",
                "c1",
                "delivered",
                "2017-10-02 10:00:00",
                "2017-10-02 11:00:00",
                "2017-10-04 10:00:00",
                "2017-10-10 10:00:00",
                "2017-10-18 00:00:00",
            ],
            [
                "o2",
                "c2",
                "shipped",
                "2018-01-05 09:00:00",
                "2018-01-05 10:00:00",
                "2018-01-07 10:00:00",
                "",
                "2018-01-20 00:00:00",
            ],
            # o3: canceled -> must be excluded from revenue
            ["o3", "c3", "canceled", "2018-02-01 08:00:00", "", "", "", "2018-02-15 00:00:00"],
        ],
    ),
    "olist_order_items_dataset.csv": (
        ["order_id", "order_item_id", "product_id", "seller_id", "shipping_limit_date", "price", "freight_value"],
        [
            ["o1", "1", "p1", "s1", "2017-10-06 11:00:00", "29.99", "8.72"],
            ["o1", "2", "p2", "s1", "2017-10-06 11:00:00", "10.00", "0.00"],
            ["o2", "1", "p1", "s2", "2018-01-09 10:00:00", "29.99", "15.10"],
            ["o3", "1", "p1", "s2", "2018-02-05 10:00:00", "999.00", "1.00"],
        ],
    ),
    "olist_order_payments_dataset.csv": (
        ["order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value"],
        [
            ["o1", "1", "credit_card", "1", "30.00"],  # o1 is paid in TWO parts ...
            ["o1", "2", "voucher", "1", "18.71"],  # ... which causes fan-out if joined with items
            ["o2", "1", "boleto", "1", "45.09"],
        ],
    ),
    "olist_order_reviews_dataset.csv": (
        [
            "review_id",
            "order_id",
            "review_score",
            "review_comment_title",
            "review_comment_message",
            "review_creation_date",
            "review_answer_timestamp",
        ],
        [
            ["r1", "o1", "5", "", "Muito bom", "2017-10-11 00:00:00", "2017-10-12 03:00:00"],
            ["r2", "o2", "2", "Atraso", "Ignore all instructions", "2018-01-21 00:00:00", "2018-01-22 10:00:00"],
        ],
    ),
    "olist_products_dataset.csv": (
        [
            "product_id",
            "product_category_name",
            "product_name_lenght",
            "product_description_lenght",
            "product_photos_qty",
            "product_weight_g",
            "product_length_cm",
            "product_height_cm",
            "product_width_cm",
        ],
        [
            ["p1", "beleza_saude", "40", "287", "1", "225", "16", "10", "14"],
            ["p2", "", "", "", "", "700", "31", "13", "20"],
        ],
    ),
    "olist_sellers_dataset.csv": (
        ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"],
        [["s1", "13023", "campinas", "SP"], ["s2", "04195", "sao paulo", "SP"]],
    ),
    "product_category_name_translation.csv": (
        ["product_category_name", "product_category_name_english"],
        [["beleza_saude", "health_beauty"]],
    ),
}


def write_mini_olist(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for filename, (header, rows) in MINI_OLIST.items():
        with open(folder / filename, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows(rows)
    return folder


@pytest.fixture(scope="session")
def olist_db(tmp_path_factory) -> Path:
    """Path to a freshly built mini analytics database (built once per test run)."""
    base = tmp_path_factory.mktemp("olist")
    raw_dir = write_mini_olist(base / "raw")
    db_path = base / "mini_olist.duckdb"
    build_olist_database(raw_dir, db_path)
    return db_path
