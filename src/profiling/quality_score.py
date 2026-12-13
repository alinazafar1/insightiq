"""Data quality score (0-100) with a transparent, documented formula.

    score = 0.40 * completeness
          + 0.20 * uniqueness
          + 0.25 * type_consistency
          + 0.15 * informativeness

Each component is itself 0-100:

- completeness     = 100 - % of all cells that are missing
- uniqueness       = 100 - % of rows that are full duplicates
- type_consistency = % of columns stored with a type that matches their
                     content (e.g. dates stored as text fail this check)
- informativeness  = % of columns that are neither empty nor constant

Outliers are deliberately NOT part of the score: unusual is not the same
as wrong. The score is a summary for comparison (before vs. after
cleaning), not a verdict; the individual warnings carry the detail.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.profiling.profiler import DatasetProfile

WEIGHTS = {
    "completeness": 0.40,
    "uniqueness": 0.20,
    "type_consistency": 0.25,
    "informativeness": 0.15,
}
GRADE_BANDS = ((90.0, "Good"), (75.0, "Fair"), (0.0, "Poor"))


@dataclass
class ScoreComponent:
    """One part of the score, with the numbers behind it."""

    name: str
    weight: float
    score: float  # 0-100
    explanation: str


@dataclass
class QualityScore:
    """The overall score plus every component used to calculate it."""

    score: float  # 0-100
    grade: str
    components: list[ScoreComponent]


def _percent(part: int, whole: int) -> float:
    return 100.0 * part / whole if whole else 100.0


def _grade(score: float) -> str:
    for threshold, label in GRADE_BANDS:
        if score >= threshold:
            return label
    return "Poor"


def calculate_quality_score(profile: DatasetProfile) -> QualityScore:
    """Calculate the score from an existing profile (no data access needed)."""
    if profile.n_rows == 0 or profile.n_cols == 0:
        # An empty dataset has no quality to measure; never call it "Good".
        return QualityScore(score=0.0, grade="No data", components=[])

    n_cols = profile.n_cols
    consistent_cols = sum(not c.stored_as_text for c in profile.columns)
    informative_cols = sum(c.non_missing > 0 and c.unique_count > 1 for c in profile.columns)

    components = [
        ScoreComponent(
            "completeness",
            WEIGHTS["completeness"],
            100.0 - profile.missing_cells_pct,
            f"{profile.missing_cells:,} of {profile.n_rows * n_cols:,} cells are missing.",
        ),
        ScoreComponent(
            "uniqueness",
            WEIGHTS["uniqueness"],
            100.0 - profile.duplicate_rows_pct,
            f"{profile.duplicate_rows:,} of {profile.n_rows:,} rows are full duplicates.",
        ),
        ScoreComponent(
            "type_consistency",
            WEIGHTS["type_consistency"],
            _percent(consistent_cols, n_cols),
            f"{consistent_cols} of {n_cols} columns are stored with a matching type.",
        ),
        ScoreComponent(
            "informativeness",
            WEIGHTS["informativeness"],
            _percent(informative_cols, n_cols),
            f"{informative_cols} of {n_cols} columns are neither empty nor constant.",
        ),
    ]
    total = sum(c.weight * c.score for c in components)
    return QualityScore(score=round(total, 1), grade=_grade(total), components=components)
