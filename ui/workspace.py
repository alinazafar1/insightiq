"""Data Workspace page: upload a file and inspect what was loaded."""

import pandas as pd
import streamlit as st

import config
from src.ingestion.loader import (
    IngestionError,
    LoadedDataset,
    list_excel_sheets,
    load_dataset,
)

ENCODING_OPTIONS = {
    "Auto-detect": None,
    "UTF-8": "utf-8-sig",
    "Windows-1252 (Western)": "cp1252",
    "Latin-1 (ISO-8859-1)": "latin-1",
}


@st.cache_data(show_spinner="Reading file...")
def cached_load(data: bytes, filename: str, sheet: str | None, encoding: str | None) -> LoadedDataset:
    """Parse once per unique (file, sheet, encoding); reruns reuse the result."""
    return load_dataset(data, filename, sheet_name=sheet, encoding=encoding)


def render_metadata(dataset: LoadedDataset) -> None:
    meta = dataset.metadata
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Rows", f"{meta.n_rows:,}")
    col2.metric("Columns", meta.n_cols)
    col3.metric("File size", f"{meta.size_bytes / 1024 / 1024:.2f} MB")
    if meta.file_type == "csv":
        col4.metric("Encoding", meta.encoding or "-")
        st.caption(f"Delimiter detected: `{meta.delimiter}`  ·  SHA-256: `{meta.sha256[:16]}…`")
    else:
        col4.metric("Sheet", meta.sheet_name or "-")
        st.caption(f"SHA-256: `{meta.sha256[:16]}…`")

    st.subheader(f"Preview (first {config.PREVIEW_ROWS} rows)")
    st.dataframe(dataset.df.head(config.PREVIEW_ROWS), width="stretch")

    st.subheader("Columns and data types")
    columns_df = pd.DataFrame(
        {"column": list(meta.columns.keys()), "dtype": list(meta.columns.values())}
    )
    st.dataframe(columns_df, width="stretch", hide_index=True)


st.title("📁 Data Workspace")
uploaded = st.file_uploader(
    f"Upload a CSV or Excel file (max {config.MAX_UPLOAD_MB} MB)",
    type=["csv", "xlsx"],
)
if uploaded is None:
    # Streamlit clears the uploader when you switch pages, so show the
    # dataset that is still loaded instead of forgetting it.
    current = st.session_state.get("dataset")
    if current is None:
        st.info("Upload a file to see its preview, columns and metadata.")
        st.stop()
    st.info(f"Currently loaded: **{current.metadata.filename}**. Upload another file to replace it.")
    render_metadata(current)
    st.stop()

data = uploaded.getvalue()
sheet = None
encoding = None
try:
    if uploaded.name.lower().endswith(".xlsx"):
        sheet = st.selectbox("Sheet", list_excel_sheets(data))
    else:
        choice = st.selectbox(
            "Text encoding",
            list(ENCODING_OPTIONS),
            help="Change this only if letters look garbled (e.g. 'SÃ£o' instead of 'São').",
        )
        encoding = ENCODING_OPTIONS[choice]
    dataset = cached_load(data, uploaded.name, sheet, encoding)
except IngestionError as error:
    st.session_state.pop("dataset", None)
    st.error(f"Could not load **{uploaded.name}**: {error}")
    st.stop()

# Share the loaded dataset with the other pages.
st.session_state["dataset"] = dataset
st.success(f"Loaded **{uploaded.name}**. Open **Data Quality** in the sidebar for its health check.")
render_metadata(dataset)