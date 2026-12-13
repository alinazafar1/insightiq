"""Tests for src.profiling: profiler, type inference, warnings and score."""

import pandas as pd
import pytest

from src.profiling.profiler import detect_kind, profile_dataset
from src.profiling.quality_checks import build_warnings, find_outliers
from src.profiling.quality_score import WEIGHTS, calculate_quality_score

# ---------- Helpers ----------


def dates_as_text(n: int) -> pd.Series:
    """n timestamps stored as plain strings, like a CSV column."""
    return pd.Series(pd.date_range("2017-01-01", periods=n, freq="h").strftime("%Y-%m-%d %H:%M:%S"))


def checks_for(warnings, column):
    """The names of all checks that fired for one column."""
    return {w.check for w in warnings if w.column == column}


# ---------- Profiler ----------


def test_profile_counts_missing_and_duplicates():
    df = pd.DataFrame(
        {
            "city": ["Lahore", None, "Karachi", "Karachi"],
            "amount": [10.0, 20.0, None, None],
        }
    )

    profile = profile_dataset(df)

    assert profile.n_rows == 4
    assert profile.missing_cells == 3
    assert profile.duplicate_rows == 1  # last row repeats the third
    city = profile.columns[0]
    assert city.missing_count == 1
    assert city.missing_pct == pytest.approx(25.0)
    assert city.unique_count == 2
    assert city.unique_pct == pytest.approx(100 * 2 / 3)  # over NON-missing values


def test_profiling_does_not_modify_the_dataframe():
    df = pd.DataFrame({"a": [1, None, 3], "b": ["x", "y", None]})
    original = df.copy()

    profile_dataset(df)

    pd.testing.assert_frame_equal(df, original)


def test_booleans_are_not_classified_as_numeric():
    assert detect_kind(pd.Series([True, False, True])) == "boolean"
    assert detect_kind(pd.Series([1, 2, 3])) == "numeric"


def test_numeric_stats_count_zeros_and_negatives():
    df = pd.DataFrame({"freight": [0.0, 0.0, -1.0, 5.0]})

    stats = profile_dataset(df).columns[0].numeric_stats

    assert stats["zeros"] == 2
    assert stats["negatives"] == 1
    assert stats["min"] == -1.0


# ---------- Type inference ----------


def test_dates_stored_as_text_are_detected():
    df = pd.DataFrame({"created": dates_as_text(100)})

    column = profile_dataset(df).columns[0]

    assert column.kind == "text"
    assert column.semantic_type == "datetime"
    assert column.stored_as_text is True


def test_numbers_stored_as_text_are_detected():
    df = pd.DataFrame({"price": pd.Series(["10.5", "20", "7.25"] * 10, dtype=object)})

    column = profile_dataset(df).columns[0]

    assert column.semantic_type == "numeric"
    assert column.stored_as_text is True


def test_identifier_and_categorical_roles():
    n = 100
    df = pd.DataFrame(
        {
            "order_id": [f"{i:032x}" for i in range(n)],
            "status": ["delivered", "shipped"] * (n // 2),
            "comment": [f"great product number {i}" for i in range(n)],
        }
    )

    roles = {c.name: c.role for c in profile_dataset(df).columns}

    assert roles["order_id"] == "identifier"
    assert roles["status"] == "categorical"
    assert roles["comment"] == "-"  # unique, but free text is not an ID


# ---------- Outliers and warnings ----------


def test_iqr_outliers_use_the_documented_fences():
    # Q1 = 3.25, Q3 = 7.75, IQR = 4.5 -> fences [-3.5, 14.5]
    series = pd.Series([1, 2, 3, 4, 5, 6, 7, 8, 9, 100])

    outliers = find_outliers(series)

    assert outliers.lower_fence == pytest.approx(-3.5)
    assert outliers.upper_fence == pytest.approx(14.5)
    assert outliers.count == 1


@pytest.mark.parametrize("values", [[1, 2, 3], [5] * 20])
def test_iqr_rule_is_skipped_when_it_does_not_apply(values):
    # Too few values, or IQR = 0 (most values identical).
    assert find_outliers(pd.Series(values)) is None


@pytest.mark.parametrize(
    ("missing", "expected_severity"),
    [(60, "high"), (10, "medium"), (1, "low")],
)
def test_missing_value_severity_thresholds(missing, expected_severity):
    df = pd.DataFrame({"x": [None] * missing + [1.0] * (100 - missing)})

    warnings = build_warnings(df, profile_dataset(df))

    severities = [w.severity for w in warnings if w.check == "missing_values"]
    assert severities == [expected_severity]


def test_warnings_flag_duplicates_text_dates_and_constants():
    df = pd.DataFrame({"created": dates_as_text(50), "country": ["BR"] * 50})
    df = pd.concat([df, df.iloc[:2]], ignore_index=True)

    warnings = build_warnings(df, profile_dataset(df))

    assert "duplicate_rows" in checks_for(warnings, "(dataset)")
    assert "stored_as_text" in checks_for(warnings, "created")
    assert "constant_column" in checks_for(warnings, "country")
    assert warnings[0].severity in ("high", "medium")  # sorted, most severe first


def test_clean_data_produces_no_warnings():
    df = pd.DataFrame({"amount": [float(i) for i in range(1, 21)], "group": ["a", "b"] * 10})

    assert build_warnings(df, profile_dataset(df)) == []


# ---------- Quality score ----------


def test_score_weights_add_up_to_one():
    assert sum(WEIGHTS.values()) == pytest.approx(1.0)


def test_score_matches_hand_calculation():
    # 4 columns, 10 rows, 2 dates stored as text, nothing missing or duplicated.
    df = pd.DataFrame(
        {
            "d1": dates_as_text(10),
            "d2": dates_as_text(10),
            "amount": [float(i) for i in range(10)],
            "group": ["a", "b"] * 5,
        }
    )

    result = calculate_quality_score(profile_dataset(df))

    # 0.40*100 + 0.20*100 + 0.25*50 + 0.15*100 = 87.5
    assert result.score == pytest.approx(87.5)
    assert result.grade == "Fair"


def test_converting_text_dates_raises_the_score():
    df = pd.DataFrame({"created": dates_as_text(30), "amount": [float(i) for i in range(30)]})
    before = calculate_quality_score(profile_dataset(df)).score

    converted = df.assign(created=pd.to_datetime(df["created"]))
    after = calculate_quality_score(profile_dataset(converted)).score

    assert after > before
    assert after == pytest.approx(100.0)


def test_empty_dataset_is_never_scored_as_good():
    result = calculate_quality_score(profile_dataset(pd.DataFrame()))

    assert result.score == 0.0
    assert result.grade == "No data"
