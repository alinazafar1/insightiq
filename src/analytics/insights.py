"""Automatic insights: short, plain-English findings computed from a query result.

Rules:
- Every number in an insight is calculated from the result table itself.
  Nothing is invented, estimated or taken from outside the data.
- Shares ("x% of ...") are only given for amounts that can be added up
  (revenue, counts). For averages and percentages we only compare values.
- Each insight says what it is based on (e.g. "of the 5 shown").
- Cautions are part of the answer: incomplete edge periods and averages built
  on few rows are pointed out instead of being presented as real findings.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from src.analytics.nl_to_sql import SqlPlan

PARTIAL_PERIOD_RATIO = 0.10  # an edge period below 10% of the median period is treated as incomplete
SMALL_SAMPLE = 100  # an average based on fewer rows than this gets a caution
COUNT_COLUMNS = ("orders", "delivered_orders", "reviews", "customers")
NON_ADDITIVE_PREFIXES = ("avg_", "average_", "median_", "pct_")


@dataclass(frozen=True)
class Insight:
    kind: str  # "trend", "ranking", "distribution" or "caution"
    text: str


def _fmt(value: float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


def _label(value, grain: str = "month") -> str:
    if isinstance(value, pd.Timestamp):
        return value.strftime("%Y") if grain == "year" else value.strftime("%b %Y")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _name(column: str) -> str:
    return column.replace("_", " ")


def is_additive(column: str) -> bool:
    """Can values of this column be summed meaningfully? (revenue yes, averages no)"""
    return not column.startswith(NON_ADDITIVE_PREFIXES)


def trim_partial_periods(data: pd.DataFrame, y: str) -> tuple[pd.DataFrame, list[pd.Series]]:
    """Remove probably-incomplete periods from both ends of a time series.

    A first or last period far below the typical value (e.g. the first weeks of a
    new shop, or a month where data collection stopped) is left out. Data must be
    sorted by time. Keeps at least 2 periods. Returns (kept rows, left-out rows).
    """
    typical = data[y].median()
    left_out = []
    while len(data) > 2 and typical > 0:
        if data[y].iloc[0] < PARTIAL_PERIOD_RATIO * typical:
            left_out.append(data.iloc[0])
            data = data.iloc[1:]
        elif data[y].iloc[-1] < PARTIAL_PERIOD_RATIO * typical:
            left_out.append(data.iloc[-1])
            data = data.iloc[:-1]
        else:
            break
    return data, left_out


def trend_insights(df: pd.DataFrame, x: str, y: str, grain: str = "month") -> list[Insight]:
    data = df[[x, y]].dropna().sort_values(x).reset_index(drop=True)
    if len(data) < 3:
        return []

    typical = data[y].median()
    data, left_out = trim_partial_periods(data, y)

    found = []
    first, last = data.iloc[0], data.iloc[-1]
    if first[y] != 0:
        change = (last[y] - first[y]) / abs(first[y]) * 100
        direction = "rose" if change > 0 else "fell" if change < 0 else "stayed flat"
        found.append(
            Insight(
                "trend",
                f"{_name(y).capitalize()} {direction} from {_fmt(first[y])} in {_label(first[x], grain)} "
                f"to {_fmt(last[y])} in {_label(last[x], grain)} ({change:+.1f}%).",
            )
        )
    peak = data.loc[data[y].idxmax()]
    found.append(Insight("trend", f"Highest {_name(y)}: {_fmt(peak[y])} in {_label(peak[x], grain)}."))
    if left_out:
        periods = ", ".join(f"{_label(row[x], grain)} ({_fmt(row[y])})" for row in sorted(left_out, key=lambda r: r[x]))
        found.append(
            Insight(
                "caution",
                f"Left out of the comparison because they are far below the typical {_fmt(typical)} "
                f"and are probably incomplete data: {periods}.",
            )
        )
    if grain == "year":
        found.append(
            Insight(
                "caution",
                "Yearly totals depend on how much of each year the data covers; a partly covered year looks smaller.",
            )
        )
    return found


def ranking_insights(df: pd.DataFrame, x: str, y: str) -> list[Insight]:
    data = df[[x, y]].dropna().sort_values(y, ascending=False).reset_index(drop=True)
    if len(data) < 2:
        return []
    top, second, bottom = data.iloc[0], data.iloc[1], data.iloc[-1]
    shown = f"the {len(data)} shown"

    if not is_additive(y):
        return [
            Insight(
                "ranking",
                f"Highest {_name(y)}: {_label(top[x])} ({_fmt(top[y])}); lowest of {shown}: "
                f"{_label(bottom[x])} ({_fmt(bottom[y])}).",
            )
        ]

    total = data[y].sum()
    if total <= 0:
        return []
    found = [Insight("ranking", f"{_label(top[x])} leads with {_fmt(top[y])} ({top[y] / total:.1%} of {shown}).")]
    if second[y] > 0:
        ratio = top[y] / second[y]
        gap = f"{ratio:.1f} times" if ratio >= 2 else f"{(ratio - 1) * 100:.1f}% more than"
        found.append(Insight("ranking", f"That is {gap} the next highest, {_label(second[x])} ({_fmt(second[y])})."))
    if len(data) >= 5:
        found.append(Insight("distribution", f"The top 3 make up {data[y].iloc[:3].sum() / total:.1%} of {shown}."))
    return found


def sample_size_cautions(df: pd.DataFrame, x: str | None, y: str | None) -> list[Insight]:
    """Averages built on few rows are unreliable. (Plain counts need no such warning.)"""
    count_column = next((c for c in COUNT_COLUMNS if c in df.columns), None)
    if count_column is None or not x or x not in df.columns or not y or is_additive(y) or len(df) < 2:
        return []
    small = df[df[count_column] < SMALL_SAMPLE]
    if small.empty:
        return []
    names = ", ".join(f"{_label(r[x])} ({_fmt(r[count_column])})" for _, r in small.head(5).iterrows())
    more = f" and {len(small) - 5} more" if len(small) > 5 else ""
    return [
        Insight(
            "caution",
            f"These values are averages of fewer than {SMALL_SAMPLE} {_name(count_column)}: {names}{more}. "
            "Treat them with care.",
        )
    ]


def single_row_insights(df: pd.DataFrame) -> list[Insight]:
    if len(df) != 1:
        return []
    row = df.iloc[0]
    averages = [c for c in df.columns if c.startswith(("average_", "avg_"))]
    medians = [c for c in df.columns if c.startswith("median_")]
    if not (averages and medians):
        return []
    mean, median = float(row[averages[0]]), float(row[medians[0]])
    if median <= 0 or abs(mean - median) / median < 0.10:
        return []
    side, pull = ("higher", "large") if mean > median else ("lower", "small")
    return [
        Insight(
            "distribution",
            f"The average ({_fmt(mean)}) is {abs(mean - median) / median:.0%} {side} than the median ({_fmt(median)}): "
            f"a few unusually {pull} values pull the average, so the median better describes a typical case.",
        )
    ]


def generate_insights(plan: SqlPlan, df: pd.DataFrame) -> list[Insight]:
    """Pick the right checks for this kind of answer. Returns [] when nothing reliable can be said."""
    if df is None or df.empty:
        return []
    hint = plan.chart
    has_axes = hint.x in df.columns and hint.y in df.columns
    found: list[Insight] = []
    if hint.kind == "line" and has_axes:
        found += trend_insights(df, hint.x, hint.y, plan.params.grain)
    elif hint.kind == "bar" and has_axes:
        found += ranking_insights(df, hint.x, hint.y)
    found += single_row_insights(df)
    found += sample_size_cautions(df, hint.x, hint.y)
    return found


if __name__ == "__main__":
    import sys

    from src.analytics.nl_to_sql import NoMatch, plan_question
    from src.analytics.query_runner import run_query

    plan = plan_question(sys.argv[1] if len(sys.argv) > 1 else "")
    if isinstance(plan, NoMatch):
        print(plan.message)
        sys.exit(0)
    result = run_query(plan.sql)
    print(f"Understood as: {plan.title}\n")
    print(result.df.head(10).to_string(index=False))
    print("\nInsights:")
    for insight in generate_insights(plan, result.df) or [Insight("none", "Nothing reliable to add.")]:
        print(f"  [{insight.kind}] {insight.text}")
