"""Build the analytics database: the Olist CSV files loaded into one DuckDB file.

Why a database file instead of reading CSVs every time?
- DuckDB stores the data in a fast column format, with types already decided.
- Later steps can open it READ-ONLY, so a query can never change the data.

Run it from the project root:
    python -m src.analytics.database
"""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb

import config

logger = logging.getLogger(__name__)

# Our short table name -> the original Kaggle file name.
# These names are fixed in code (never taken from user input), so it is safe
# to put them into the CREATE TABLE statement below.
OLIST_FILES: dict[str, str] = {
    "customers": "olist_customers_dataset.csv",
    "geolocation": "olist_geolocation_dataset.csv",
    "order_items": "olist_order_items_dataset.csv",
    "order_payments": "olist_order_payments_dataset.csv",
    "order_reviews": "olist_order_reviews_dataset.csv",
    "orders": "olist_orders_dataset.csv",
    "products": "olist_products_dataset.csv",
    "sellers": "olist_sellers_dataset.csv",
    "category_translation": "product_category_name_translation.csv",
}

# Zip code prefixes are codes, not quantities: keep them as text so that a
# value like "01037" never loses its leading zero.
FORCED_TYPES: dict[str, dict[str, str]] = {
    "customers": {"customer_zip_code_prefix": "VARCHAR"},
    "geolocation": {"geolocation_zip_code_prefix": "VARCHAR"},
    "sellers": {"seller_zip_code_prefix": "VARCHAR"},
}


class DatabaseBuildError(Exception):
    """The analytics database could not be built."""


def find_missing_files(raw_dir: Path) -> list[str]:
    return [name for name in OLIST_FILES.values() if not (raw_dir / name).is_file()]


def build_olist_database(
    raw_dir: Path = config.OLIST_RAW_DIR,
    db_path: Path = config.ANALYTICS_DB_PATH,
) -> dict[str, int]:
    """Load every Olist CSV into a fresh DuckDB file. Returns rows per table.

    The database is built in a temporary file first and only renamed at the
    end, so a failure half-way never leaves a broken database behind.
    """
    missing = find_missing_files(raw_dir)
    if missing:
        raise DatabaseBuildError(f"Missing files in {raw_dir}: {', '.join(missing)}")

    db_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = db_path.with_name(db_path.stem + "_building.duckdb")
    temp_path.unlink(missing_ok=True)

    row_counts: dict[str, int] = {}
    try:
        with duckdb.connect(str(temp_path)) as con:
            for table, filename in OLIST_FILES.items():
                params = {"path": str(raw_dir / filename)}
                options = "header = true"
                if table in FORCED_TYPES:
                    params["types"] = FORCED_TYPES[table]
                    options += ", types = $types"
                con.execute(
                    f"CREATE TABLE {table} AS SELECT * FROM read_csv($path, {options})",
                    params,
                )
                row_counts[table] = con.execute(f"SELECT COUNT(*) FROM {table}").fetchall()[0][0]
                logger.info("Loaded %s: %s rows", table, f"{row_counts[table]:,}")
    except duckdb.Error as error:
        temp_path.unlink(missing_ok=True)
        raise DatabaseBuildError(f"Could not load {table}: {error}") from error

    temp_path.replace(db_path)
    return row_counts


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    counts = build_olist_database()
    print(f"\nBuilt {config.ANALYTICS_DB_PATH.name} with {len(counts)} tables:")
    for name, rows in counts.items():
        print(f"  {name:<22}{rows:>10,}")
