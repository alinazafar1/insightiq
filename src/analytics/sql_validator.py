"""SQL validator: decide whether a query is safe to run BEFORE it touches the database.

Rules (everything not explicitly allowed is rejected):
1. Exactly one statement, and it must be a SELECT (or UNION/INTERSECT/EXCEPT of SELECTs).
2. Only tables and columns listed in the semantic layer. `SELECT *` expands to
   allowed columns only.
3. Only functions on an allow-list (blocks file readers such as read_csv,
   read_text, glob, and system functions such as getenv).
4. No SELECT ... INTO, no schema-qualified names (information_schema.tables).
5. A row limit is always present and never above config.SQL_MAX_ROWS.

The query that runs is the SAFE REWRITTEN version returned here, never the
original text.
"""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError
from sqlglot.optimizer.qualify import qualify

import config
from src.analytics.database import OLIST_FILES
from src.analytics.semantic_layer import OLIST_MODEL, SemanticModel

DIALECT = "duckdb"

ALLOWED_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)

# sqlglot class names of functions analysts need. Anything else is rejected.
ALLOWED_FUNCTIONS = frozenset(
    {
        # aggregates
        "Count",
        "Sum",
        "Avg",
        "Min",
        "Max",
        "Median",
        "Stddev",
        "CountIf",
        "PercentileCont",
        # numbers and logic
        "Round",
        "Abs",
        "Coalesce",
        "Nullif",
        "Greatest",
        "Least",
        "Case",
        "If",
        "Cast",
        "TryCast",
        "Exists",
        # dates
        "CurrentDate",
        "DateDiff",
        "DateTrunc",
        "TimestampTrunc",
        "Extract",
        "Year",
        "Quarter",
        "Month",
        "Day",
        "DayOfWeek",
        "TimeToStr",
        "TimeToUnix",
        # text
        "Lower",
        "Upper",
        "Trim",
        "Length",
        "Concat",
        # window functions
        "RowNumber",
        "Rank",
        "DenseRank",
        "Lag",
        "Lead",
    }
)


class UnsafeQueryError(Exception):
    """The query was rejected. The message explains why, in plain language."""


@dataclass(frozen=True)
class ValidatedQuery:
    sql: str  # the safe, rewritten SQL that will actually run
    tables: frozenset[str]
    row_limit: int


def _parse_single_statement(sql: str) -> exp.Expression:
    if not sql or not sql.strip():
        raise UnsafeQueryError("The query is empty.")
    if len(sql) > config.SQL_MAX_LENGTH:
        raise UnsafeQueryError(f"The query is longer than {config.SQL_MAX_LENGTH} characters.")
    try:
        statements = [s for s in sqlglot.parse(sql, read=DIALECT) if s is not None]
    except ParseError as error:
        raise UnsafeQueryError(f"The query could not be understood: {error}") from error
    if len(statements) != 1:
        raise UnsafeQueryError(f"Exactly one statement is allowed; found {len(statements)}.")
    tree = statements[0]
    if not isinstance(tree, ALLOWED_ROOTS):
        raise UnsafeQueryError(f"Only SELECT queries are allowed (got {type(tree).__name__.upper()}).")
    return tree


def _check_tables(tree: exp.Expression, model: SemanticModel) -> set[str]:
    cte_names = {cte.alias_or_name for cte in tree.find_all(exp.CTE)}
    shadowing = cte_names & set(OLIST_FILES)
    if shadowing:
        raise UnsafeQueryError(f"A WITH name may not reuse a table name: {', '.join(sorted(shadowing))}.")

    used = set()
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise UnsafeQueryError("Reading from files or table functions is not allowed.")
        if table.args.get("db") or table.args.get("catalog"):
            raise UnsafeQueryError(f"Schema-qualified names are not allowed: {table.sql(DIALECT)}.")
        if table.name in cte_names:
            continue
        if table.name not in model.tables:
            raise UnsafeQueryError(f"Table '{table.name}' is not available for analysis.")
        used.add(table.name)
    if not used:
        raise UnsafeQueryError("The query must read from at least one allowed table.")
    return used


def _check_functions_and_clauses(tree: exp.Expression) -> None:
    if tree.find(exp.Into):
        raise UnsafeQueryError("SELECT ... INTO is not allowed.")

    for func in tree.find_all(exp.Func):
        if isinstance(func, exp.Connector):  # AND / OR are operators, not functions
            continue
        name = type(func).__name__

        if name not in ALLOWED_FUNCTIONS:
            shown = func.name if isinstance(func, exp.Anonymous) else name
            raise UnsafeQueryError(f"Function '{shown}' is not allowed.")


def _check_columns(tree: exp.Expression, model: SemanticModel) -> exp.Expression:
    """Resolve every column against the allow-list; unknown columns are rejected."""
    # Built from the ordered column dicts, so SELECT * keeps the documented column order.
    schema = {name: {col: "VARCHAR" for col in info.columns} for name, info in model.tables.items()}
    try:
        return qualify(tree, schema=schema, dialect=DIALECT, validate_qualify_columns=True)
    except Exception as error:  # sqlglot raises several error types here
        raise UnsafeQueryError(f"Column check failed: {error}") from error


def _apply_row_limit(tree: exp.Expression, max_rows: int) -> tuple[exp.Expression, int]:
    if isinstance(tree, exp.Select):
        limit = tree.args.get("limit")
        if limit is None:
            return tree.limit(max_rows), max_rows
        value = limit.expression
        if not (isinstance(value, exp.Literal) and value.is_int):
            raise UnsafeQueryError("LIMIT must be a plain whole number.")
        requested = int(value.this)
        if requested <= max_rows:
            return tree, requested
        return tree.limit(max_rows), max_rows
    # UNION / INTERSECT / EXCEPT: wrap it and limit the outside.
    wrapped = exp.select("*").from_(tree.subquery("result")).limit(max_rows)
    return wrapped, max_rows


def validate_sql(sql: str, model: SemanticModel = OLIST_MODEL, max_rows: int = config.SQL_MAX_ROWS) -> ValidatedQuery:
    """Check a query against every rule. Returns the safe SQL or raises UnsafeQueryError."""
    tree = _parse_single_statement(sql)
    tables = _check_tables(tree, model)
    _check_functions_and_clauses(tree)
    tree = _check_columns(tree, model)
    tree, row_limit = _apply_row_limit(tree, max_rows)
    return ValidatedQuery(sql=tree.sql(dialect=DIALECT), tables=frozenset(tables), row_limit=row_limit)


if __name__ == "__main__":
    import sys

    query = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        checked = validate_sql(query)
        print(f"ALLOWED  (tables: {', '.join(sorted(checked.tables))}, row limit: {checked.row_limit})")
        print(checked.sql)
    except UnsafeQueryError as reason:
        print(f"BLOCKED  {reason}")
