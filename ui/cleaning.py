"""Data Cleaning page: review suggested steps, preview the effect, then save a cleaned copy."""

import json

import pandas as pd
import streamlit as st

from src.cleaning.cleaner import CleaningError, CleaningStep, apply_steps, suggest_steps
from src.cleaning.export import build_cleaning_record, save_cleaned_dataset
from src.ingestion.loader import LoadedDataset
from src.profiling.profiler import profile_dataset
from src.profiling.quality_score import calculate_quality_score
from ui.shared import analyse, dataset_key

MISSING_OPTIONS = {
    "Leave as is (recommended)": None,
    "Drop rows where it is missing": ("drop_missing_rows", {}),
    "Fill with median (numbers only)": ("fill_missing", {"strategy": "median"}),
    "Fill with most frequent value": ("fill_missing", {"strategy": "mode"}),
}


def choose_suggested_steps(suggested: list[CleaningStep]) -> list[CleaningStep]:
    """Show suggestions with a tick box each; return the ones the user keeps."""
    st.subheader("1. Review suggested steps")
    if not suggested:
        st.success("No cleaning steps suggested for this dataset.")
        return []
    table = pd.DataFrame(
        {
            "apply": True,
            "operation": [s.operation for s in suggested],
            "column": [s.column or "(all)" for s in suggested],
            "reason": [s.reason for s in suggested],
        }
    )
    edited = st.data_editor(
        table,
        hide_index=True,
        width="stretch",
        disabled=["operation", "column", "reason"],
        column_config={"apply": st.column_config.CheckboxColumn("Apply?")},
    )
    return [step for step, keep in zip(suggested, edited["apply"]) if keep]


def choose_missing_value_step(profile) -> list[CleaningStep]:
    """Optional, explicit missing-value treatment. Never pre-selected."""
    columns = [c.name for c in profile.columns if c.missing_count and c.semantic_type != "datetime"]
    with st.expander("Optional: handle missing values in one column"):
        st.caption(
            "Not suggested automatically: blanks are often valid (e.g. orders not yet delivered). "
            "Date columns are excluded because filling them would invent events."
        )
        if not columns:
            st.write("No eligible columns have missing values.")
            return []
        column = st.selectbox("Column", columns)
        choice = MISSING_OPTIONS[st.radio("Treatment", list(MISSING_OPTIONS))]
        if choice is None:
            return []
        operation, params = choice
        return [CleaningStep(operation, column, dict(params), reason="Chosen by user.")]


def render_before_after(before_df: pd.DataFrame, result, before_score: float) -> None:
    st.subheader("2. Preview the effect (nothing is saved yet)")
    after_score = calculate_quality_score(profile_dataset(result.df)).score
    c1, c2, c3 = st.columns(3)
    c1.metric("Quality score", f"{after_score:.1f}", f"{after_score - before_score:+.1f} vs. original")
    c2.metric("Rows", f"{len(result.df):,}", f"{len(result.df) - len(before_df):+,}", delta_color="off")
    c3.metric("Columns", len(result.df.columns))

    log = result.log_frame()[
        ["operation", "column", "cells_changed", "rows_before", "rows_after", "description", "failed_examples"]
    ]
    st.markdown("**What each step will do**")
    st.dataframe(log, hide_index=True, width="stretch")
    if any(entry.failed_examples for entry in result.log):
        st.warning("Some values could not be converted and will become missing. Check `failed_examples` above.")

    st.markdown("**Column types: before → after**")
    types = pd.DataFrame({"before": before_df.dtypes.astype(str)})
    after_types = result.df.dtypes.astype(str)
    if len(after_types) == len(types):  # column names may have been renamed
        types["after"] = after_types.values
        types["after_name"] = list(result.df.columns)
    st.dataframe(types, width="stretch")

    original_tab, cleaned_tab = st.tabs(["Original (first 5 rows)", "Cleaned (first 5 rows)"])
    original_tab.dataframe(before_df.head(), width="stretch")
    cleaned_tab.dataframe(result.df.head(), width="stretch")


st.title("🧹 Data Cleaning")
dataset: LoadedDataset | None = st.session_state.get("dataset")
if dataset is None:
    st.info("No dataset loaded yet. Upload a file on the **Data Workspace** page first.")
    st.stop()

meta = dataset.metadata
st.caption(f"Dataset: **{meta.filename}** · the original upload is never changed; a cleaned copy is created.")
profile, _, score = analyse(dataset_key(meta), dataset.df)

steps = choose_suggested_steps(suggest_steps(dataset.df, profile)) + choose_missing_value_step(profile)
if not steps:
    st.info("Select at least one step to preview a cleaned copy.")
    st.stop()

try:
    result = apply_steps(dataset.df, steps)
except CleaningError as error:
    st.error(f"This plan cannot be applied: {error}")
    st.stop()

render_before_after(dataset.df, result, score.score)

st.subheader("3. Confirm")
if st.button("Apply and save cleaned copy", type="primary"):
    data_path, log_path = save_cleaned_dataset(meta, steps, result)
    st.session_state["cleaned"] = {"result": result, "steps": steps, "source_key": dataset_key(meta)}
    st.success(f"Saved `{data_path.name}` and its cleaning log in `data/processed/`.")

record = build_cleaning_record(meta, steps, result)
st.download_button(
    "Download cleaning log (JSON)",
    json.dumps(record, indent=2, default=str),
    file_name=f"{meta.filename}_cleaning_log.json",
    mime="application/json",
)
