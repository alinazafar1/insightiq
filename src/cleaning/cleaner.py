"""Controlled, logged data cleaning.

Rules this module follows:
- The input DataFrame is NEVER modified. Every operation returns a new copy.
- Every operation is described as data (a CleaningStep), so a cleaning plan
  can be shown to the user, saved, and re-run later (reproducibility).
- Every applied step produces a log entry saying exactly what changed,
  including values that could NOT be converted.
- Nothing invents data: missing dates are never filled, outliers are never
  removed, and filling missing values only happens when the user asks.
"""

from __future__ import annotations

import re
import warnings
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

import pandas as pd
from pandas.api import types as ptypes

from src.profiling.profiler import DatasetProfile

EXAMPLE_LIMIT = 3


class CleaningError(Exception):
    """Raised when a cleaning step cannot be applied."""


@dataclass
class CleaningStep:
    """One requested operation. Plain data, so it can be saved as JSON."""

    operation: str
    column: str | None = None
    params: dict = field(default_factory=dict)
    reason: str = ""  # why it was suggested, shown to the user


@dataclass
class LogEntry:
    """What one applied step actually did."""

    operation: str
    column: str | None
    params: dict
    rows_before: int
    rows_after: int
    cells_changed: int
    description: str
    failed_examples: list[str] = field(default_factory=list)
    applied_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass
class CleaningResult:
    """The cleaned copy plus the full log of what happened."""

    df: pd.DataFrame
    log: list[LogEntry]

    def log_frame(self) -> pd.DataFrame:
        return pd.DataFrame([asdict(entry) for entry in self.log])


# ---------- Individual operations: (df, step) -> (new_df, log entry) ----------


def _require_column(df: pd.DataFrame, column: str | None) -> str:
    if column is None or column not in df.columns:
        raise CleaningError(f"Column '{column}' does not exist.")
    return column


def _snake_case(name: str) -> str:
    name = re.sub(r"[^0-9a-zA-Z]+", "_", str(name).strip())
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return name.strip("_").lower() or "column"


def normalize_column_names(df: pd.DataFrame, step: CleaningStep) -> tuple[pd.DataFrame, LogEntry]:
    new_names = [_snake_case(c) for c in df.columns]
    if len(set(new_names)) != len(new_names):
        raise CleaningError("Normalizing would create duplicate column names.")
    renamed = {old: new for old, new in zip(df.columns, new_names) if old != new}
    out = df.rename(columns=renamed)
    return out, LogEntry(
        step.operation,
        None,
        {"renamed": renamed},
        len(df),
        len(out),
        0,
        f"Renamed {len(renamed)} column(s) to snake_case.",
    )


def drop_duplicates(df: pd.DataFrame, step: CleaningStep) -> tuple[pd.DataFrame, LogEntry]:
    out = df.drop_duplicates().reset_index(drop=True)
    removed = len(df) - len(out)
    return out, LogEntry(
        step.operation,
        None,
        step.params,
        len(df),
        len(out),
        0,
        f"Removed {removed:,} fully duplicated row(s); the first copy was kept.",
    )


def _convert(df: pd.DataFrame, step: CleaningStep, converter, label: str) -> tuple[pd.DataFrame, LogEntry]:
    column = _require_column(df, step.column)
    original = df[column]
    converted = converter(original)
    failed_mask = original.notna() & converted.isna()
    failed = int(failed_mask.sum())
    out = df.copy()
    out[column] = converted
    description = f"Converted '{column}' to {label}."
    if failed:
        description += f" {failed:,} value(s) could not be converted and are now missing."
    return out, LogEntry(
        step.operation,
        column,
        step.params,
        len(df),
        len(out),
        int(original.notna().sum()) - failed,
        description,
        failed_examples=[str(v) for v in original[failed_mask].unique()[:EXAMPLE_LIMIT]],
    )


def _to_datetime(series: pd.Series) -> pd.Series:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        return pd.to_datetime(series, errors="coerce")


def convert_datetime(df: pd.DataFrame, step: CleaningStep) -> tuple[pd.DataFrame, LogEntry]:
    return _convert(df, step, _to_datetime, "datetime")


def convert_numeric(df: pd.DataFrame, step: CleaningStep) -> tuple[pd.DataFrame, LogEntry]:
    return _convert(df, step, lambda s: pd.to_numeric(s, errors="coerce"), "a number")


def strip_whitespace(df: pd.DataFrame, step: CleaningStep) -> tuple[pd.DataFrame, LogEntry]:
    column = _require_column(df, step.column)
    original = df[column]
    if not ptypes.is_string_dtype(original) and not ptypes.is_object_dtype(original):
        raise CleaningError(f"'{column}' is not a text column.")
    stripped = original.where(original.isna(), original.astype(str).str.strip())
    changed = int((original.notna() & (original != stripped)).sum())
    out = df.copy()
    out[column] = stripped
    return out, LogEntry(
        step.operation,
        column,
        step.params,
        len(df),
        len(out),
        changed,
        f"Removed leading/trailing spaces in {changed:,} value(s) of '{column}'.",
    )


def fill_missing(df: pd.DataFrame, step: CleaningStep) -> tuple[pd.DataFrame, LogEntry]:
    """Fill blanks with median, mode or a constant. Only on explicit request."""
    column = _require_column(df, step.column)
    original = df[column]
    strategy = step.params.get("strategy")
    if ptypes.is_datetime64_any_dtype(original):
        raise CleaningError("Refusing to fill missing dates: that would invent events.")
    if strategy == "median":
        if not ptypes.is_numeric_dtype(original) or ptypes.is_bool_dtype(original):
            raise CleaningError("Median filling needs a numeric column.")
        value = original.median()
    elif strategy == "mode":
        modes = original.mode(dropna=True)
        if modes.empty:
            raise CleaningError(f"'{column}' has no values to take a mode from.")
        value = modes.iloc[0]
    elif strategy == "constant":
        if "value" not in step.params:
            raise CleaningError("A constant fill needs a 'value' parameter.")
        value = step.params["value"]
    else:
        raise CleaningError(f"Unknown fill strategy '{strategy}'.")
    missing = int(original.isna().sum())
    out = df.copy()
    out[column] = original.fillna(value)
    return out, LogEntry(
        step.operation,
        column,
        {**step.params, "fill_value": str(value)},
        len(df),
        len(out),
        missing,
        f"Filled {missing:,} missing value(s) in '{column}' with {strategy} ({value}).",
    )


def drop_missing_rows(df: pd.DataFrame, step: CleaningStep) -> tuple[pd.DataFrame, LogEntry]:
    column = _require_column(df, step.column)
    out = df.dropna(subset=[column]).reset_index(drop=True)
    removed = len(df) - len(out)
    return out, LogEntry(
        step.operation,
        column,
        step.params,
        len(df),
        len(out),
        0,
        f"Removed {removed:,} row(s) where '{column}' was missing.",
    )


OPERATIONS = {
    "normalize_column_names": normalize_column_names,
    "drop_duplicates": drop_duplicates,
    "convert_datetime": convert_datetime,
    "convert_numeric": convert_numeric,
    "strip_whitespace": strip_whitespace,
    "fill_missing": fill_missing,
    "drop_missing_rows": drop_missing_rows,
}


# ---------- Running a plan ----------


def apply_steps(df: pd.DataFrame, steps: list[CleaningStep]) -> CleaningResult:
    """Apply steps in order to a COPY of df and log each one."""
    current = df.copy()
    log: list[LogEntry] = []
    for step in steps:
        operation = OPERATIONS.get(step.operation)
        if operation is None:
            raise CleaningError(f"Unknown operation '{step.operation}'.")
        current, entry = operation(current, step)
        log.append(entry)
    return CleaningResult(df=current, log=log)


# ---------- Suggestions (never applied automatically) ----------


def _has_padding(series: pd.Series) -> bool:
    values = series.dropna().astype(str)
    return bool((values != values.str.strip()).any())


def suggest_steps(df: pd.DataFrame, profile: DatasetProfile) -> list[CleaningStep]:
    """Propose safe steps based on the profile. The user decides what to apply."""
    steps: list[CleaningStep] = []
    if profile.duplicate_rows:
        steps.append(
            CleaningStep(
                "drop_duplicates",
                reason=f"{profile.duplicate_rows:,} fully duplicated rows.",
            )
        )
    for col in profile.columns:
        if col.kind == "text" and _has_padding(df[col.name]):
            steps.append(
                CleaningStep(
                    "strip_whitespace",
                    col.name,
                    reason="Some values have leading/trailing spaces.",
                )
            )
        if col.stored_as_text and col.semantic_type == "datetime":
            steps.append(
                CleaningStep(
                    "convert_datetime",
                    col.name,
                    reason="Dates are stored as text.",
                )
            )
        elif col.stored_as_text and col.semantic_type == "numeric":
            steps.append(
                CleaningStep(
                    "convert_numeric",
                    col.name,
                    reason="Numbers are stored as text.",
                )
            )
    if any(_snake_case(c) != c for c in df.columns):
        # Last, so earlier steps can still refer to the original column names.
        steps.append(
            CleaningStep(
                "normalize_column_names",
                reason="Column names are not in snake_case.",
            )
        )
    return steps
