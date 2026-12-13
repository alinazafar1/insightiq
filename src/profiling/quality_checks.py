"""Turn profile measurements into data-quality warnings.

Each warning says what was found, how serious it is, and what the user could
do about it. Warnings are suggestions for a human to review: nothing here
changes the data, and an unusual value is not automatically an error.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from src.profiling.profiler import ColumnProfile, DatasetProfile

HIGH_MISSING_PCT = 50.0
MEDIUM_MISSING_PCT = 5.0
IQR_MULTIPLIER = 1.5
MIN_VALUES_FOR_OUTLIERS = 10
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


@dataclass
class OutlierInfo:
    """Values outside the IQR fences of a numeric column."""

    lower_fence: float
    upper_fence: float
    count: int
    pct: float  # share of non-missing values, 0-100


@dataclass
class QualityWarning:
    """One finding for the user to review."""

    severity: str  # "high", "medium" or "low"
    column: str  # column name, or "(dataset)"
    check: str  # short machine-friendly name of the check
    message: str
    recommendation: str


def find_outliers(series: pd.Series) -> OutlierInfo | None:
    """Apply the IQR rule. Returns None when the rule does not apply.

    Fences: Q1 - 1.5 * IQR and Q3 + 1.5 * IQR, where IQR = Q3 - Q1.
    Skipped for small columns and when IQR is 0 (most values identical),
    because then almost every other value would be flagged.
    """
    values = series.dropna()
    if len(values) < MIN_VALUES_FOR_OUTLIERS:
        return None
    q1, q3 = values.quantile(0.25), values.quantile(0.75)
    iqr = q3 - q1
    if iqr == 0:
        return None
    lower, upper = q1 - IQR_MULTIPLIER * iqr, q3 + IQR_MULTIPLIER * iqr
    count = int(((values < lower) | (values > upper)).sum())
    return OutlierInfo(float(lower), float(upper), count, 100.0 * count / len(values))


def _column_warnings(df: pd.DataFrame, col: ColumnProfile) -> list[QualityWarning]:
    found: list[QualityWarning] = []

    if col.missing_count:
        if col.missing_pct >= HIGH_MISSING_PCT:
            severity = "high"
        elif col.missing_pct >= MEDIUM_MISSING_PCT:
            severity = "medium"
        else:
            severity = "low"
        found.append(
            QualityWarning(
                severity,
                col.name,
                "missing_values",
                f"{col.missing_count:,} missing values ({col.missing_pct:.1f}% of rows).",
                "Check whether blanks are expected (e.g. not-yet-delivered orders) before filling or dropping them.",
            )
        )

    if col.non_missing and col.unique_count == 1:
        found.append(
            QualityWarning(
                "low",
                col.name,
                "constant_column",
                "Every non-missing value is the same, so the column carries no information.",
                "Consider excluding it from analysis.",
            )
        )

    if col.stored_as_text:
        found.append(
            QualityWarning(
                "medium",
                col.name,
                "stored_as_text",
                f"Looks like {col.semantic_type} values stored as text.",
                f"Convert to {col.semantic_type} so it can be sorted, filtered and calculated.",
            )
        )

    if col.role == "identifier" and col.unique_pct < 100.0:
        found.append(
            QualityWarning(
                "low",
                col.name,
                "repeated_identifier",
                f"ID-like column has repeated values ({col.unique_pct:.1f}% unique).",
                "It may not uniquely identify rows; check before using it as a key.",
            )
        )

    if col.kind == "numeric" and col.role != "identifier" and col.numeric_stats:
        negatives = int(col.numeric_stats["negatives"] or 0)
        if negatives:
            found.append(
                QualityWarning(
                    "low",
                    col.name,
                    "negative_values",
                    f"{negatives:,} negative values.",
                    "Confirm negatives are valid here (e.g. refunds), not entry errors.",
                )
            )
        outliers = find_outliers(df[col.name])
        if outliers and outliers.count:
            found.append(
                QualityWarning(
                    "low",
                    col.name,
                    "outliers_iqr",
                    f"{outliers.count:,} values ({outliers.pct:.1f}%) fall outside "
                    f"[{outliers.lower_fence:,.2f}, {outliers.upper_fence:,.2f}] (IQR rule).",
                    "Investigate them; unusual is not the same as wrong. Do not delete automatically.",
                )
            )
    return found


def build_warnings(df: pd.DataFrame, profile: DatasetProfile) -> list[QualityWarning]:
    """All warnings for a dataset, most severe first."""
    found: list[QualityWarning] = []
    if profile.duplicate_rows:
        found.append(
            QualityWarning(
                "medium",
                "(dataset)",
                "duplicate_rows",
                f"{profile.duplicate_rows:,} fully duplicated rows ({profile.duplicate_rows_pct:.2f}%).",
                "Review them; remove only if they are true duplicates, not repeat purchases.",
            )
        )
    for col in profile.columns:
        found.extend(_column_warnings(df, col))
    return sorted(found, key=lambda w: SEVERITY_ORDER[w.severity])


def warnings_to_frame(found: list[QualityWarning]) -> pd.DataFrame:
    """Warnings as a table for display."""
    return pd.DataFrame(
        [vars(w) for w in found],
        columns=["severity", "column", "check", "message", "recommendation"],
    )
