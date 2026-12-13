"""Safe query runner: the ONLY way InsightIQ runs SQL on the analytics database.

Layers of protection, in order:
1. validate_sql()   - rejects anything that is not a safe, allow-listed SELECT.
2. read_only=True   - the database file itself refuses any change.
3. no external access - DuckDB may not read or write files, or reach the internet.
4. lock_configuration - a query cannot switch these settings back off.
5. timeout + memory limit - one heavy query cannot freeze the laptop.
6. row cap - at most config.SQL_MAX_ROWS rows come back.

Try it from the project root:
    python -m src.analytics.query_runner "SELECT order_status, COUNT(*) AS n FROM orders GROUP BY 1"
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pandas as pd

import config
from src.analytics.sql_validator import validate_sql


class QueryExecutionError(Exception):
    """The query was valid but could not be run (missing database, timeout, ...)."""


@dataclass
class QueryResult:
    df: pd.DataFrame
    sql: str  # the validated SQL that actually ran
    truncated: bool  # True if more rows existed than we returned
    elapsed_seconds: float


def open_readonly_connection(db_path: Path = config.ANALYTICS_DB_PATH) -> duckdb.DuckDBPyConnection:
    if not db_path.is_file():
        raise QueryExecutionError(
            f"Analytics database not found at {db_path}. Build it with: python -m src.analytics.database"
        )
    return duckdb.connect(
        str(db_path),
        read_only=True,
        config={
            "enable_external_access": False,
            "lock_configuration": True,
            "memory_limit": config.SQL_MEMORY_LIMIT,
        },
    )


def run_query(
    sql: str,
    db_path: Path = config.ANALYTICS_DB_PATH,
    max_rows: int = config.SQL_MAX_ROWS,
    timeout_seconds: float = config.SQL_TIMEOUT_SECONDS,
) -> QueryResult:
    """Validate, then run. Raises UnsafeQueryError or QueryExecutionError."""
    # Ask for ONE extra row: if it arrives, we know the result was cut off.
    validated = validate_sql(sql, max_rows=max_rows + 1)

    with open_readonly_connection(db_path) as con:
        timer = threading.Timer(timeout_seconds, con.interrupt)
        start = time.perf_counter()
        timer.start()
        try:
            df = con.execute(validated.sql).df()
        except duckdb.InterruptException as error:
            raise QueryExecutionError(
                f"The query took longer than {timeout_seconds:g} seconds and was stopped."
            ) from error
        except duckdb.Error as error:
            raise QueryExecutionError(f"The database could not run the query: {error}") from error
        finally:
            timer.cancel()
        elapsed = time.perf_counter() - start

    truncated = len(df) > max_rows
    return QueryResult(df=df.head(max_rows), sql=validated.sql, truncated=truncated, elapsed_seconds=elapsed)


if __name__ == "__main__":
    import sys

    from src.analytics.sql_validator import UnsafeQueryError

    query = sys.argv[1] if len(sys.argv) > 1 else ""
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else config.SQL_TIMEOUT_SECONDS
    try:
        result = run_query(query, timeout_seconds=seconds)
    except (UnsafeQueryError, QueryExecutionError) as problem:
        print(f"{type(problem).__name__}: {problem}")
    else:
        print(result.df.head(20).to_string(index=False))
        note = " (cut off at the row limit)" if result.truncated else ""
        print(f"\n{len(result.df)} rows{note} in {result.elapsed_seconds:.2f}s")
