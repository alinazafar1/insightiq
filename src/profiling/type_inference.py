"""Infer what a column *means*, beyond how pandas stored it.

CSV files store everything as text, so a column of dates or prices often
arrives with a text dtype. These functions test a sample of the values and
report what the column most likely contains, plus its likely role
(identifier, category, ...). Nothing here modifies the data.
"""

from __future__ import annotations

import re
import warnings
from dataclasses import dataclass

import pandas as pd

SAMPLE_SIZE = 1_000
PARSE_THRESHOLD = 0.95  # at least 95% of sampled values must convert
CATEGORY_MAX_UNIQUE = 50
IDENTIFIER_MIN_UNIQUE_PCT = 90.0
BOOLEAN_WORDS = {"true", "false", "yes", "no", "y", "n", "t", "f"}
ID_NAME_PATTERN = re.compile(r"(^id$|_id$|^id_|uuid|_key$|_code$)", re.IGNORECASE)


@dataclass
class SemanticInfo:
    """What a column most likely contains and how it is likely used."""

    semantic_type: str  # numeric, boolean, datetime, text
    stored_as_text: bool  # True when the meaning differs from the dtype
    parse_rate: float  # share of sampled values that converted, 0-1
    role: str  # identifier, categorical or "-"


def _sample(values: pd.Series) -> pd.Series:
    if len(values) > SAMPLE_SIZE:
        return values.sample(SAMPLE_SIZE, random_state=42)
    return values


def _numeric_rate(sample: pd.Series) -> float:
    converted = pd.to_numeric(sample, errors="coerce")
    return float(converted.notna().mean())


def _datetime_rate(sample: pd.Series) -> float:
    with warnings.catch_warnings():
        # pandas warns when it cannot infer one format; a low rate says the same.
        warnings.simplefilter("ignore", UserWarning)
        converted = pd.to_datetime(sample, errors="coerce")
    return float(converted.notna().mean())


def _boolean_rate(sample: pd.Series) -> float:
    words = sample.astype(str).str.strip().str.lower()
    return float(words.isin(BOOLEAN_WORDS).mean())


def infer_text_meaning(series: pd.Series) -> tuple[str, float]:
    """For a text column, test which type its values convert to.

    Order matters: numbers first (so '2017' is not read as a date),
    then booleans, then dates.
    """
    sample = _sample(series.dropna().astype(str))
    if sample.empty:
        return "text", 0.0
    for semantic_type, rate_function in (
        ("numeric", _numeric_rate),
        ("boolean", _boolean_rate),
        ("datetime", _datetime_rate),
    ):
        rate = rate_function(sample)
        if rate >= PARSE_THRESHOLD:
            return semantic_type, rate
    return "text", 0.0


def _has_no_spaces(series: pd.Series) -> bool:
    """Codes and IDs are single tokens; free text such as comments has spaces."""
    sample = _sample(series.dropna().astype(str))
    return bool(len(sample)) and not sample.str.contains(r"\s").any()


def infer_role(series: pd.Series, kind: str, unique_count: int, unique_pct: float, non_missing: int) -> str:
    """Guess how a column is used: identifier, categorical or nothing special."""
    name = str(series.name)
    if ID_NAME_PATTERN.search(name) and unique_pct >= IDENTIFIER_MIN_UNIQUE_PCT:
        return "identifier"
    if kind == "text" and unique_pct == 100.0 and non_missing >= 50 and _has_no_spaces(series):
        return "identifier"
    if kind in ("text", "boolean") and 0 < unique_count <= CATEGORY_MAX_UNIQUE:
        return "categorical"
    return "-"


def infer_semantics(
    series: pd.Series, kind: str, unique_count: int, unique_pct: float, non_missing: int
) -> SemanticInfo:
    """Combine type and role inference for one column."""
    if kind == "text":
        semantic_type, parse_rate = infer_text_meaning(series)
    else:
        semantic_type, parse_rate = kind, 1.0
    stored_as_text = kind == "text" and semantic_type != "text"
    role = infer_role(series, semantic_type, unique_count, unique_pct, non_missing)
    return SemanticInfo(semantic_type, stored_as_text, parse_rate, role)
