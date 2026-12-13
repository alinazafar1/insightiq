"""Tests for src.cleaning.cleaner."""

import json
from dataclasses import asdict

import pandas as pd
import pytest

from src.cleaning.cleaner import CleaningError, CleaningStep, apply_steps, suggest_steps
from src.profiling.profiler import profile_dataset

# ---------- Helpers ----------


def messy_frame() -> pd.DataFrame:
    """A small dataset with one of each problem the cleaner handles."""
    rows = 30
    return pd.DataFrame(
        {
            "Order ID": [f"A{i}" for i in range(rows)],
            "City Name": [" Lahore "] + ["Karachi"] * (rows - 1),
            "Created At": ["2017-01-02 10:00:00"] * (rows - 1) + ["not a date"],
            "Amount": pd.Series(["10.5"] * (rows - 1) + ["abc"], dtype=object),
        }
    )


def run(df, *steps):
    return apply_steps(df, list(steps))


# ---------- Safety rules ----------


def test_original_dataframe_is_never_modified():
    df = messy_frame()
    original = df.copy()

    run(
        df,
        CleaningStep("strip_whitespace", "City Name"),
        CleaningStep("convert_datetime", "Created At"),
        CleaningStep("normalize_column_names"),
    )

    pd.testing.assert_frame_equal(df, original)


def test_every_applied_step_is_logged_in_order():
    result = run(
        messy_frame(),
        CleaningStep("strip_whitespace", "City Name"),
        CleaningStep("normalize_column_names"),
    )

    assert [entry.operation for entry in result.log] == ["strip_whitespace", "normalize_column_names"]


def test_failed_conversions_are_counted_and_shown():
    result = run(messy_frame(), CleaningStep("convert_datetime", "Created At"))

    entry = result.log[0]
    assert "1 value(s) could not be converted" in entry.description
    assert entry.failed_examples == ["not a date"]
    assert entry.cells_changed == 29
    assert pd.api.types.is_datetime64_any_dtype(result.df["Created At"])


def test_missing_dates_are_never_filled():
    df = pd.DataFrame({"delivered": pd.to_datetime(["2017-01-01", None])})

    with pytest.raises(CleaningError, match="invent events"):
        run(df, CleaningStep("fill_missing", "delivered", {"strategy": "constant", "value": "2017-01-01"}))


@pytest.mark.parametrize(
    ("step", "message"),
    [
        (CleaningStep("delete_everything"), "Unknown operation"),
        (CleaningStep("convert_numeric", "no_such_column"), "does not exist"),
        (CleaningStep("fill_missing", "Amount", {"strategy": "magic"}), "Unknown fill strategy"),
        (CleaningStep("fill_missing", "Amount", {"strategy": "constant"}), "needs a 'value'"),
    ],
)
def test_invalid_steps_are_refused(step, message):
    with pytest.raises(CleaningError, match=message):
        run(messy_frame(), step)


def test_cleaning_plan_can_be_saved_as_json():
    steps = suggest_steps(messy_frame(), profile_dataset(messy_frame()))

    saved = json.dumps([asdict(step) for step in steps])
    restored = [CleaningStep(**item) for item in json.loads(saved)]

    assert restored == steps


# ---------- Individual operations ----------


def test_drop_duplicates_keeps_first_copy():
    df = pd.DataFrame({"a": [1, 1, 2], "b": ["x", "x", "y"]})

    result = run(df, CleaningStep("drop_duplicates"))

    assert len(result.df) == 2
    assert result.log[0].rows_before == 3
    assert result.log[0].rows_after == 2


def test_strip_whitespace_counts_changed_values_and_keeps_missing():
    df = pd.DataFrame({"city": [" Lahore ", "Karachi", None]})

    result = run(df, CleaningStep("strip_whitespace", "city"))

    assert result.df["city"].tolist()[:2] == ["Lahore", "Karachi"]
    assert pd.isna(result.df["city"].iloc[2])
    assert result.log[0].cells_changed == 1


def test_convert_numeric():
    result = run(messy_frame(), CleaningStep("convert_numeric", "Amount"))

    assert result.df["Amount"].iloc[0] == pytest.approx(10.5)
    assert result.log[0].failed_examples == ["abc"]


def test_normalize_column_names():
    df = pd.DataFrame({"Order ID": [1], "customerName": [2], "  Total (R$) ": [3]})

    result = run(df, CleaningStep("normalize_column_names"))

    assert list(result.df.columns) == ["order_id", "customer_name", "total_r"]


def test_normalize_refuses_to_create_duplicate_names():
    df = pd.DataFrame({"Order ID": [1], "order_id": [2]})

    with pytest.raises(CleaningError, match="duplicate column names"):
        run(df, CleaningStep("normalize_column_names"))


@pytest.mark.parametrize(
    ("strategy", "params", "expected"),
    [("median", {}, 2.0), ("constant", {"value": 0}, 0.0)],
)
def test_fill_missing_numeric(strategy, params, expected):
    df = pd.DataFrame({"x": [1.0, None, 3.0]})

    result = run(df, CleaningStep("fill_missing", "x", {"strategy": strategy, **params}))

    assert result.df["x"].iloc[1] == pytest.approx(expected)
    assert result.log[0].cells_changed == 1


def test_drop_missing_rows():
    df = pd.DataFrame({"x": [1.0, None, 3.0]})

    result = run(df, CleaningStep("drop_missing_rows", "x"))

    assert result.df["x"].tolist() == [1.0, 3.0]


# ---------- Suggestions ----------


def test_suggestions_cover_each_problem_and_rename_last():
    df = pd.concat([messy_frame(), messy_frame().iloc[:1]], ignore_index=True)

    steps = suggest_steps(df, profile_dataset(df))
    operations = [step.operation for step in steps]

    assert operations[0] == "drop_duplicates"
    assert ("strip_whitespace", "City Name") in [(s.operation, s.column) for s in steps]
    assert ("convert_datetime", "Created At") in [(s.operation, s.column) for s in steps]
    assert operations[-1] == "normalize_column_names"
    assert all(step.reason for step in steps)


def test_suggestions_never_include_filling_or_dropping_rows():
    df = pd.DataFrame({"x": [1.0, None, 3.0] * 10, "y": ["a", None, "b"] * 10})

    operations = {step.operation for step in suggest_steps(df, profile_dataset(df))}

    assert operations.isdisjoint({"fill_missing", "drop_missing_rows"})


def test_suggested_plan_runs_end_to_end():
    df = messy_frame()

    result = apply_steps(df, suggest_steps(df, profile_dataset(df)))

    assert "created_at" in result.df.columns
    assert pd.api.types.is_datetime64_any_dtype(result.df["created_at"])
