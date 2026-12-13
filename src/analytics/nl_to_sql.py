"""Rule-based NL -> SQL: turn a plain-English question into safe, correct SQL.

No AI and no internet needed. Each supported question type ("intent") has:
- trigger words that recognise it,
- a hand-written SQL template that respects each table's grain (no fan-out),
- a plain-language explanation and the assumptions behind the numbers.

User text is NEVER pasted into SQL. Only values we parsed and checked
(a number from 1-50, a year from our list, a state code from our list) are used.
If no intent matches, we say so honestly instead of guessing.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

BRAZIL_STATES = frozenset(
    {
        "AC",
        "AL",
        "AM",
        "AP",
        "BA",
        "CE",
        "DF",
        "ES",
        "GO",
        "MA",
        "MG",
        "MS",
        "MT",
        "PA",
        "PB",
        "PE",
        "PI",
        "PR",
        "RJ",
        "RN",
        "RO",
        "RR",
        "RS",
        "SC",
        "SE",
        "SP",
        "TO",
    }
)
DATA_YEARS = frozenset({2016, 2017, 2018})
DEFAULT_TOP_N = 10
MAX_TOP_N = 50

# Orders that never became real sales are excluded from revenue figures.
EXCLUDED_STATUSES = "('canceled', 'unavailable')"
REVENUE_ASSUMPTION = "Revenue = sum of item prices (excluding freight); canceled and unavailable orders are excluded."

TIME_WORDS = r"month|monthly|trend|over time|per year|yearly|by year|annual|each year|timeline"


@dataclass(frozen=True)
class Params:
    top_n: int = DEFAULT_TOP_N
    year: int | None = None
    state: str | None = None
    grain: str = "month"  # "month" or "year"
    by_state: bool = False


@dataclass(frozen=True)
class ChartHint:
    kind: str  # "bar", "line" or "table"
    x: str | None = None
    y: str | None = None


@dataclass(frozen=True)
class Intent:
    name: str
    title: str
    required: tuple[str, ...]  # every pattern must match
    build_sql: Callable[[Params], str]
    explanation: str
    assumptions: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()  # each match makes this intent a better fit
    chart: Callable[[Params], ChartHint] = lambda p: ChartHint("table")


@dataclass(frozen=True)
class SqlPlan:
    intent: str
    title: str
    sql: str
    explanation: str
    assumptions: tuple[str, ...]
    chart: ChartHint
    params: Params


@dataclass(frozen=True)
class NoMatch:
    message: str
    suggestions: tuple[str, ...] = field(default_factory=tuple)


# ---------- Reading parameters from the question ----------


def extract_params(question: str) -> Params:
    text = question.lower()
    top_n = DEFAULT_TOP_N
    match = re.search(r"\b(?:top|best|largest|biggest|first)\s+(\d{1,3})\b", text)
    if match:
        top_n = max(1, min(int(match.group(1)), MAX_TOP_N))

    years = [int(y) for y in re.findall(r"\b(20\d\d)\b", text) if int(y) in DATA_YEARS]
    states = [w for w in re.findall(r"\b([A-Z]{2})\b", question) if w in BRAZIL_STATES]
    grain = "year" if re.search(r"\b(year|yearly|annual)\b", text) and not years else "month"
    return Params(
        top_n=top_n,
        year=years[0] if years else None,
        state=states[0] if states else None,
        grain=grain,
        by_state=bool(re.search(r"\bstates?\b|\bregions?\b|\bwhere\b", text)),
    )


def _order_filters(p: Params, alias: str = "o", revenue: bool = False) -> str:
    """WHERE conditions built only from validated values."""
    conditions = []
    if revenue:
        conditions.append(f"{alias}.order_status NOT IN {EXCLUDED_STATUSES}")
    if p.year is not None:
        conditions.append(f"year({alias}.order_purchase_timestamp) = {int(p.year)}")
    return ("WHERE " + " AND ".join(conditions)) if conditions else ""


def _period(p: Params, column: str) -> str:
    return f"date_trunc('{p.grain}', {column})"


# ---------- SQL templates (each respects the grain of its tables) ----------


def _orders_over_time(p: Params) -> str:
    return (
        f"SELECT {_period(p, 'o.order_purchase_timestamp')} AS period, COUNT(*) AS orders "
        f"FROM orders o {_order_filters(p)} GROUP BY 1 ORDER BY 1"
    )


def _revenue_over_time(p: Params) -> str:
    return (
        f"SELECT {_period(p, 'o.order_purchase_timestamp')} AS period, ROUND(SUM(i.price), 2) AS revenue "
        "FROM order_items i JOIN orders o ON o.order_id = i.order_id "
        f"{_order_filters(p, revenue=True)} GROUP BY 1 ORDER BY 1"
    )


def _orders_by_status(p: Params) -> str:
    return (
        "SELECT o.order_status, COUNT(*) AS orders, "
        "ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct_of_orders "
        f"FROM orders o {_order_filters(p)} GROUP BY 1 ORDER BY orders DESC"
    )


def _top_categories(p: Params) -> str:
    return (
        "SELECT COALESCE(t.product_category_name_english, p.product_category_name, 'unknown') AS category, "
        "ROUND(SUM(i.price), 2) AS revenue, COUNT(DISTINCT i.order_id) AS orders "
        "FROM order_items i JOIN orders o ON o.order_id = i.order_id "
        "JOIN products p ON p.product_id = i.product_id "
        "LEFT JOIN category_translation t ON t.product_category_name = p.product_category_name "
        f"{_order_filters(p, revenue=True)} GROUP BY 1 ORDER BY revenue DESC LIMIT {p.top_n}"
    )


def _top_sellers(p: Params) -> str:
    return (
        "SELECT i.seller_id, s.seller_state, ROUND(SUM(i.price), 2) AS revenue, "
        "COUNT(DISTINCT i.order_id) AS orders "
        "FROM order_items i JOIN orders o ON o.order_id = i.order_id "
        "JOIN sellers s ON s.seller_id = i.seller_id "
        f"{_order_filters(p, revenue=True)} GROUP BY 1, 2 ORDER BY revenue DESC LIMIT {p.top_n}"
    )


def _customers_by_state(p: Params) -> str:
    return (
        "SELECT c.customer_state AS state, COUNT(DISTINCT c.customer_unique_id) AS customers "
        "FROM orders o JOIN customers c ON c.customer_id = o.customer_id "
        f"{_order_filters(p)} GROUP BY 1 ORDER BY customers DESC LIMIT {p.top_n}"
    )


def _orders_by_state(p: Params) -> str:
    return (
        "SELECT c.customer_state AS state, COUNT(*) AS orders "
        "FROM orders o JOIN customers c ON c.customer_id = o.customer_id "
        f"{_order_filters(p)} GROUP BY 1 ORDER BY orders DESC LIMIT {p.top_n}"
    )


def _payment_types(p: Params) -> str:
    # Payments only: never joined with order_items (both have many rows per order).
    year_filter = f"WHERE pay.order_id IN (SELECT o.order_id FROM orders o {_order_filters(p)})" if p.year else ""
    return (
        "SELECT pay.payment_type, COUNT(DISTINCT pay.order_id) AS orders, "
        "ROUND(SUM(pay.payment_value), 2) AS amount_paid "
        f"FROM order_payments pay {year_filter} GROUP BY 1 ORDER BY amount_paid DESC"
    )


def _review_scores(p: Params) -> str:
    year_filter = f"WHERE r.order_id IN (SELECT o.order_id FROM orders o {_order_filters(p)})" if p.year else ""
    return (
        "SELECT r.review_score, COUNT(*) AS reviews, "
        "ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct_of_reviews "
        f"FROM order_reviews r {year_filter} GROUP BY 1 ORDER BY 1"
    )


def _delivery_time(p: Params) -> str:
    days = "date_diff('day', o.order_purchase_timestamp, o.order_delivered_customer_date)"
    conditions = ["o.order_delivered_customer_date IS NOT NULL"]
    if p.year is not None:
        conditions.append(f"year(o.order_purchase_timestamp) = {int(p.year)}")
    if p.state is not None:
        conditions.append(f"c.customer_state = '{p.state}'")
    where = "WHERE " + " AND ".join(conditions)
    join = "JOIN customers c ON c.customer_id = o.customer_id "
    if p.by_state and p.state is None:
        return (
            f"SELECT c.customer_state AS state, ROUND(AVG({days}), 1) AS avg_delivery_days, "
            f"COUNT(*) AS delivered_orders FROM orders o {join}{where} "
            f"GROUP BY 1 ORDER BY avg_delivery_days DESC LIMIT {p.top_n}"
        )
    return (
        f"SELECT ROUND(AVG({days}), 1) AS avg_delivery_days, MEDIAN({days}) AS median_delivery_days, "
        f"COUNT(*) AS delivered_orders FROM orders o {join}{where}"
    )


def _late_deliveries(p: Params) -> str:
    late = "CAST(o.order_delivered_customer_date AS DATE) > CAST(o.order_estimated_delivery_date AS DATE)"
    year = f" AND year(o.order_purchase_timestamp) = {int(p.year)}" if p.year else ""
    return (
        f"SELECT COUNT(*) AS delivered_orders, CAST(COUNT_IF({late}) AS BIGINT) AS late_orders, "
        f"ROUND(100.0 * COUNT_IF({late}) / COUNT(*), 2) AS late_pct "
        f"FROM orders o WHERE o.order_delivered_customer_date IS NOT NULL{year}"
    )


def _average_order_value(p: Params) -> str:
    # Step 1: one row per order (sum its items). Step 2: average over orders.
    return (
        "WITH order_totals AS ("
        "SELECT i.order_id, SUM(i.price + i.freight_value) AS order_value "
        "FROM order_items i JOIN orders o ON o.order_id = i.order_id "
        f"{_order_filters(p, revenue=True)} GROUP BY i.order_id) "
        "SELECT COUNT(*) AS orders, ROUND(AVG(order_value), 2) AS average_order_value, "
        "ROUND(MEDIAN(order_value), 2) AS median_order_value FROM order_totals"
    )


def _repeat_customers(p: Params) -> str:
    return (
        "WITH per_person AS ("
        "SELECT c.customer_unique_id, COUNT(DISTINCT o.order_id) AS order_count "
        "FROM orders o JOIN customers c ON c.customer_id = o.customer_id "
        f"{_order_filters(p)} GROUP BY 1) "
        "SELECT COUNT(*) AS customers, CAST(COUNT_IF(order_count > 1) AS BIGINT) AS repeat_customers, "
        "ROUND(100.0 * COUNT_IF(order_count > 1) / COUNT(*), 2) AS repeat_pct FROM per_person"
    )


INTENTS: tuple[Intent, ...] = (
    Intent(
        "revenue_over_time",
        "Revenue over time",
        (r"revenue|sales|gmv|turnover", TIME_WORDS),
        _revenue_over_time,
        "Adds up item prices for each period, using the order's purchase date.",
        (REVENUE_ASSUMPTION, "The first and last months of the dataset are incomplete."),
        chart=lambda p: ChartHint("line", "period", "revenue"),
    ),
    Intent(
        "orders_over_time",
        "Orders over time",
        (r"\border", TIME_WORDS),
        _orders_over_time,
        "Counts orders per period by purchase date (all statuses).",
        ("The first and last months of the dataset are incomplete.",),
        chart=lambda p: ChartHint("line", "period", "orders"),
    ),
    Intent(
        "orders_by_status",
        "Orders by status",
        (r"status",),
        _orders_by_status,
        "Counts orders in each status and its share of all orders.",
        optional=(r"\border",),
        chart=lambda p: ChartHint("bar", "order_status", "orders"),
    ),
    Intent(
        "top_categories",
        "Top product categories by revenue",
        (r"categor",),
        _top_categories,
        "Adds up item prices per product category (English name where available).",
        (REVENUE_ASSUMPTION, "Products with no category are shown as 'unknown'."),
        optional=(r"revenue|sales|top|best|sell",),
        chart=lambda p: ChartHint("bar", "category", "revenue"),
    ),
    Intent(
        "top_sellers",
        "Top sellers by revenue",
        (r"seller|vendor|merchant", r"revenue|sales|top|best|biggest|earn"),
        _top_sellers,
        "Adds up item prices per seller.",
        (REVENUE_ASSUMPTION,),
        chart=lambda p: ChartHint("bar", "seller_id", "revenue"),
    ),
    Intent(
        "customers_by_state",
        "Customers by state",
        (r"customer|buyer|client|people", r"\bstates?\b|\bregions?\b|\bwhere\b"),
        _customers_by_state,
        "Counts distinct real customers (customer_unique_id) per state.",
        ("A customer who ordered from two states is counted in both.",),
        chart=lambda p: ChartHint("bar", "state", "customers"),
    ),
    Intent(
        "orders_by_state",
        "Orders by state",
        (r"\border", r"\bstates?\b|\bregions?\b|\bwhere\b"),
        _orders_by_state,
        "Counts orders by the customer's state.",
        chart=lambda p: ChartHint("bar", "state", "orders"),
    ),
    Intent(
        "payment_types",
        "Payment methods",
        (r"payment|\bpay\b|\bpaid\b|boleto|credit card|voucher",),
        _payment_types,
        "Counts orders and amount paid per payment method, from the payments table only.",
        ("An order paid with two methods is counted under both.", "Amount paid includes freight."),
        chart=lambda p: ChartHint("bar", "payment_type", "amount_paid"),
    ),
    Intent(
        "review_scores",
        "Review score distribution",
        (r"review|rating|score|satisf|stars?",),
        _review_scores,
        "Counts reviews for each score from 1 (worst) to 5 (best).",
        chart=lambda p: ChartHint("bar", "review_score", "reviews"),
    ),
    Intent(
        "late_deliveries",
        "Late deliveries",
        (r"\blate\b|delay|on[- ]time",),
        _late_deliveries,
        "Compares the delivery date with the promised date for every delivered order.",
        ("Late = delivered on a later calendar day than estimated.", "Orders not yet delivered are excluded."),
    ),
    Intent(
        "delivery_time",
        "Delivery time",
        (r"deliver", r"time|days|long|fast|quick|speed|average"),
        _delivery_time,
        "Days from purchase to delivery, for delivered orders only.",
        ("Orders not yet delivered are excluded.",),
        optional=(r"\bstates?\b",),
        chart=lambda p: (
            ChartHint("bar", "state", "avg_delivery_days") if p.by_state and not p.state else ChartHint("table")
        ),
    ),
    Intent(
        "average_order_value",
        "Average order value",
        (r"average order value|\baov\b|basket|average (?:order|purchase|spend)|ticket",),
        _average_order_value,
        "Totals each order first (items + freight), then averages over orders, so payments cannot double-count.",
        ("Canceled and unavailable orders are excluded.",),
    ),
    Intent(
        "repeat_customers",
        "Repeat customers",
        (r"repeat|returning|loyal|more than one order|come back|again",),
        _repeat_customers,
        "Counts real customers (customer_unique_id) with more than one order.",
    ),
)

EXAMPLE_QUESTIONS = (
    "How has revenue changed per month?",
    "What are the top 5 product categories by revenue?",
    "Which states have the most customers?",
    "What is the average delivery time by state?",
    "What percentage of deliveries are late?",
    "What is the average order value?",
    "How many customers are repeat customers?",
    "Which payment methods are used most?",
    "What is the distribution of review scores?",
    "How many orders are in each status?",
)


def _score(intent: Intent, text: str) -> int:
    if not all(re.search(pattern, text) for pattern in intent.required):
        return 0
    return len(intent.required) * 10 + sum(1 for pattern in intent.optional if re.search(pattern, text))


def plan_question(question: str) -> SqlPlan | NoMatch:
    """Match the question to the best intent and build its SQL plan."""
    text = (question or "").strip().lower()
    if not text:
        return NoMatch("Please type a question.", EXAMPLE_QUESTIONS)

    scored = [(_score(intent, text), intent) for intent in INTENTS]
    best_score, best = max(scored, key=lambda pair: pair[0])
    if best_score == 0:
        return NoMatch(
            "I can't answer that question reliably yet, so I won't guess. Try one of these:",
            EXAMPLE_QUESTIONS,
        )

    return _build_plan(best, extract_params(question))


def _build_plan(intent: Intent, params: Params) -> SqlPlan:
    assumptions = list(intent.assumptions)
    if params.year is not None:
        assumptions.append(f"Only orders purchased in {params.year}.")
    return SqlPlan(
        intent=intent.name,
        title=intent.title,
        sql=intent.build_sql(params),
        explanation=intent.explanation,
        assumptions=tuple(assumptions),
        chart=intent.chart(params),
        params=params,
    )


def plan_for(intent_name: str, params: Params = Params()) -> SqlPlan:
    """Build a plan for a known intent directly (used by the dashboard, no question text needed)."""
    intent = next((i for i in INTENTS if i.name == intent_name), None)
    if intent is None:
        raise ValueError(f"Unknown intent: {intent_name}")
    if params.year is not None and params.year not in DATA_YEARS:
        raise ValueError(f"Year must be one of {sorted(DATA_YEARS)}.")
    return _build_plan(intent, params)


if __name__ == "__main__":
    import sys

    from src.analytics.query_runner import QueryExecutionError, run_query
    from src.analytics.sql_validator import UnsafeQueryError

    plan = plan_question(sys.argv[1] if len(sys.argv) > 1 else "")
    if isinstance(plan, NoMatch):
        print(plan.message)
        for example in plan.suggestions:
            print(f"  - {example}")
        sys.exit(0)

    print(f"Understood as: {plan.title}  [{plan.intent}]")
    print(f"How: {plan.explanation}")
    for assumption in plan.assumptions:
        print(f"Assumption: {assumption}")
    try:
        result = run_query(plan.sql)
    except (UnsafeQueryError, QueryExecutionError) as problem:
        print(f"{type(problem).__name__}: {problem}")
    else:
        print(f"\nSQL that ran:\n{result.sql}\n")
        print(result.df.head(20).to_string(index=False))
