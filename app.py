"""InsightIQ - Streamlit entry point.

This file only handles the user interface. All data logic lives in src/,
so the UI can later be replaced (e.g. by React + FastAPI) without
rewriting the analytics.
"""

import logging

import pandas as pd
import streamlit as st

import config
from src.ingestion.loader import (
    IngestionError,
    LoadedDataset,
    list_excel_sheets,
    load_dataset,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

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


def main() -> None:
    st.set_page_config(page_title="InsightIQ", page_icon="📊", layout="wide")
    st.title("📊 InsightIQ")
    st.caption("Autonomous AI Data Analyst & Business Intelligence Platform")

    st.header("Data Workspace")
    uploaded = st.file_uploader(
        f"Upload a CSV or Excel file (max {config.MAX_UPLOAD_MB} MB)",
        type=["csv", "xlsx"],
    )
    if uploaded is None:
        st.info("Upload a file to see its preview, columns and metadata.")
        return

    data = uploaded.getvalue()
    sheet = None
    encoding = None

    try:
        if uploaded.name.lower().endswith(".xlsx"):
            sheets = list_excel_sheets(data)
            sheet = st.selectbox("Sheet", sheets)
        else:
            choice = st.selectbox(
                "Text encoding",
                list(ENCODING_OPTIONS),
                help="Change this only if letters look garbled (e.g. 'SÃ£o' instead of 'São').",
            )
            encoding = ENCODING_OPTIONS[choice]

        dataset = cached_load(data, uploaded.name, sheet, encoding)
    except IngestionError as error:
        st.error(f"Could not load **{uploaded.name}**: {error}")
        return

    st.success(f"Loaded **{uploaded.name}**")
    render_metadata(dataset)


main()