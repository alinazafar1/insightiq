"""Automated data profiling: describe a dataset and each of its columns.

The profiler only *measures*. It never changes the data. Later modules
(quality score, cleaning suggestions) are built on these measurements.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd
from pandas.api import types as ptypes

from src.profiling.type_inference import infer_semantics

TOP_VALUES_COUNT = 5


@dataclass
class ColumnProfile:
    """Measurements for one column."""

    name: str
    dtype: str
    kind: str  # "numeric", "boolean", "datetime", "text" or "other"
    non_missing: int
    missing_count: int
    missing_pct: float  # share of ALL rows that are missing, 0-100
    unique_count: int
    unique_pct: float  # share of NON-missing values that are distinct, 0-100
    top_values: list[tuple[str, int]]
    numeric_stats: dict[str, float | None] | None = None
    semantic_type: str = "text"  # what the values mean (may differ from dtype)
    stored_as_text: bool = False  # e.g. dates or numbers saved as text
    role: str = "-"  # identifier, categorical or "-"


@dataclass
class DatasetProfile:
    """Measurements for a whole dataset."""

    n_rows: int
    n_cols: int
    memory_mb: float
    missing_cells: int
    missing_cells_pct: float
    duplicate_rows: int
    duplicate_rows_pct: float
    columns: list[ColumnProfile]

    def to_frame(self) -> pd.DataFrame:
        """One row per column, ready to display as a table."""
        return pd.DataFrame(
            {
                "column": c.name,
                "kind": c.kind,
                "semantic_type": c.semantic_type,
                "stored_as_text": c.stored_as_text,
                "role": c.role,
                "dtype": c.dtype,
                "missing": c.missing_count,
                "missing_%": round(c.missing_pct, 2),
                "unique": c.unique_count,
                "unique_%": round(c.unique_pct, 2),
            }
            for c in self.columns
        )


def detect_kind(series: pd.Series) -> str:
    """Classify a column by its storage type.

    Booleans are checked first because pandas also treats them as numeric.
    """
    if ptypes.is_bool_dtype(series):
        return "boolean"
    if ptypes.is_numeric_dtype(series):
        return "numeric"
    if ptypes.is_datetime64_any_dtype(series):
        return "datetime"
    if ptypes.is_string_dtype(series) or ptypes.is_object_dtype(series):
        return "text"
    return "other"


def _percent(part: int, whole: int) -> float:
    return 100.0 * part / whole if whole else 0.0


def _as_float(value) -> float | None:
    """Convert to a plain float; NaN (e.g. std of one value) becomes None."""
    number = float(value)
    return None if math.isnan(number) else number


def _numeric_stats(series: pd.Series) -> dict[str, float | None]:
    values = series.dropna()
    return {
        "min": _as_float(values.min()) if len(values) else None,
        "max": _as_float(values.max()) if len(values) else None,
        "mean": _as_float(values.mean()) if len(values) else None,
        "median": _as_float(values.median()) if len(values) else None,
        "std": _as_float(values.std()) if len(values) else None,
        "zeros": float((values == 0).sum()),
        "negatives": float((values < 0).sum()),
    }


def profile_column(series: pd.Series) -> ColumnProfile:
    """Measure a single column."""
    n_rows = len(series)
    missing = int(series.isna().sum())
    non_missing = n_rows - missing
    unique = int(series.nunique(dropna=True))
    kind = detect_kind(series)

    top = series.value_counts(dropna=True).head(TOP_VALUES_COUNT)
    top_values = [(str(value), int(count)) for value, count in top.items()]
    unique_pct = _percent(unique, non_missing)
    semantics = infer_semantics(series, kind, unique, unique_pct, non_missing)

    return ColumnProfile(
        name=str(series.name),
        dtype=str(series.dtype),
        kind=kind,
        non_missing=non_missing,
        missing_count=missing,
        missing_pct=_percent(missing, n_rows),
        unique_count=unique,
        unique_pct=unique_pct,
        top_values=top_values,
        numeric_stats=_numeric_stats(series) if kind == "numeric" else None,
        semantic_type=semantics.semantic_type,
        stored_as_text=semantics.stored_as_text,
        role=semantics.role,
    )


def profile_dataset(df: pd.DataFrame) -> DatasetProfile:
    """Measure a whole DataFrame. The DataFrame is not modified."""
    n_rows, n_cols = df.shape
    missing_cells = int(df.isna().sum().sum())
    duplicate_rows = int(df.duplicated().sum())

    return DatasetProfile(
        n_rows=n_rows,
        n_cols=n_cols,
        memory_mb=df.memory_usage(deep=True).sum() / (1024 * 1024),
        missing_cells=missing_cells,
        missing_cells_pct=_percent(missing_cells, n_rows * n_cols),
        duplicate_rows=duplicate_rows,
        duplicate_rows_pct=_percent(duplicate_rows, n_rows),
        columns=[profile_column(df[name]) for name in df.columns],
    )
