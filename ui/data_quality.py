"""Data Quality page: profile, quality score and warnings for the loaded dataset."""

import pandas as pd
import streamlit as st

from src.ingestion.loader import LoadedDataset
from src.profiling.profiler import DatasetProfile, profile_dataset
from src.profiling.quality_checks import QualityWarning, build_warnings, warnings_to_frame
from src.profiling.quality_score import QualityScore, calculate_quality_score

SEVERITY_ICONS = {"high": "🔴 high", "medium": "🟠 medium", "low": "🟡 low"}


@st.cache_data(show_spinner="Profiling dataset...")
def analyse(cache_key: str, _df: pd.DataFrame) -> tuple[DatasetProfile, list[QualityWarning], QualityScore]:
    """Profile once per dataset version.

    The leading underscore in `_df` tells Streamlit not to hash the whole
    DataFrame; `cache_key` (file hash + sheet + encoding) identifies it instead.
    """
    profile = profile_dataset(_df)
    return profile, build_warnings(_df, profile), calculate_quality_score(profile)


def render_score(score: QualityScore) -> None:
    st.subheader("Data quality score")
    left, right = st.columns([1, 3])
    left.metric("Score", f"{score.score:.1f} / 100", score.grade, delta_color="off", delta_arrow="off")
    with right:
        cols = st.columns(len(score.components) or 1)
        for col, part in zip(cols, score.components):
            col.metric(part.name.replace("_", " ").title(), f"{part.score:.1f}", f"weight {part.weight:.0%}", delta_color="off", delta_arrow="off")
    with st.expander("How is this score calculated?"):
        st.markdown(
            "**score = 0.40 × completeness + 0.20 × uniqueness "
            "+ 0.25 × type consistency + 0.15 × informativeness**\n\n"
            "Each part is scored 0-100. Outliers are not penalised, because unusual "
            "values are not necessarily wrong. Grades: 90+ Good, 75-90 Fair, below 75 Poor."
        )
        for part in score.components:
            st.markdown(f"- **{part.name.replace('_', ' ').title()}** ({part.score:.2f}): {part.explanation}")


def render_overview(profile: DatasetProfile) -> None:
    st.subheader("Overview")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Rows", f"{profile.n_rows:,}")
    c2.metric("Columns", profile.n_cols)
    c3.metric("Missing cells", f"{profile.missing_cells:,}", f"{profile.missing_cells_pct:.2f}%", delta_color="off", delta_arrow="off")
    c4.metric("Duplicate rows", f"{profile.duplicate_rows:,}", f"{profile.duplicate_rows_pct:.2f}%", delta_color="off", delta_arrow="off")


def render_warnings(found: list[QualityWarning]) -> None:
    st.subheader(f"Warnings ({len(found)})")
    if not found:
        st.success("No data-quality warnings found.")
        return
    table = warnings_to_frame(found)
    table["severity"] = table["severity"].map(SEVERITY_ICONS)
    st.dataframe(table, width="stretch", hide_index=True)


def render_column_details(profile: DatasetProfile) -> None:
    st.subheader("Column profile")
    st.dataframe(profile.to_frame(), width="stretch", hide_index=True)

    names = [c.name for c in profile.columns]
    chosen = st.selectbox("Inspect a column", names)
    column = profile.columns[names.index(chosen)]
    left, right = st.columns(2)
    with left:
        st.markdown("**Most frequent values**")
        st.dataframe(
            pd.DataFrame(column.top_values, columns=["value", "count"]),
            width="stretch", hide_index=True,
        )
    with right:
        if column.numeric_stats:
            st.markdown("**Numeric summary**")
            stats = pd.DataFrame(column.numeric_stats.items(), columns=["statistic", "value"])
            st.dataframe(stats, width="stretch", hide_index=True)
        else:
            st.markdown(f"**Meaning:** {column.semantic_type}  ·  **Role:** {column.role}")


st.title("🩺 Data Quality")
dataset: LoadedDataset | None = st.session_state.get("dataset")
if dataset is None:
    st.info("No dataset loaded yet. Upload a file on the **Data Workspace** page first.")
    st.stop()

meta = dataset.metadata
st.caption(f"Dataset: **{meta.filename}**" + (f" · sheet **{meta.sheet_name}**" if meta.sheet_name else ""))
cache_key = f"{meta.sha256}|{meta.sheet_name}|{meta.encoding}"
profile, found, score = analyse(cache_key, dataset.df)

render_score(score)
render_overview(profile)
render_warnings(found)
render_column_details(profile)