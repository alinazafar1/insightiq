"""Analysis History page: every question answered on the AI Analyst page, saved on this computer.

Saved SQL is never trusted: "Run again" sends it through the validator and the
read-only runner, exactly like a new question.
"""

import pandas as pd
import streamlit as st

import config
from src.analytics.history import MAX_ENTRIES, clear_history, load_history
from src.analytics.query_runner import QueryExecutionError, run_query
from src.analytics.sql_validator import UnsafeQueryError
from ui.history_store import history_db_path
from ui.safe_text import plain

SOURCE_NAMES = {"rules": "Built-in rules", "llm": "AI model"}
FILTERS = ["All", *SOURCE_NAMES.values()]

st.title("Analysis History")
st.caption(
    f"The last {MAX_ENTRIES} questions answered on the AI Analyst page. "
    + (
        "On this online demo they are kept only for your own browser session and other visitors cannot see them."
        if config.PUBLIC_DEMO
        else "They are saved only on this computer (data/processed/history.sqlite) and are never sent anywhere."
    )
)

entries = load_history(db_path=history_db_path())
if not entries:
    st.info("No questions yet. Ask one on the AI Analyst page and it will appear here.")
    st.page_link("ui/ai_analyst.py", label="Go to the AI Analyst page", icon=":material/query_stats:")
    st.stop()

search_col, filter_col = st.columns([2, 1])
search = search_col.text_input("Search questions", placeholder="e.g. revenue").strip().lower()
source = filter_col.segmented_control("Answered by", FILTERS, default="All") or "All"

shown = [e for e in entries if search in e.question.lower() and source in ("All", SOURCE_NAMES.get(e.answered_by))]
st.caption(f"Showing {len(shown)} of {len(entries)} saved questions. Click a row to see its SQL.")
if not shown:
    st.warning("No saved question matches this search.")
    st.stop()

table = pd.DataFrame(
    {
        "Asked at": [e.asked_at for e in shown],
        "Question": [e.question for e in shown],
        "Understood as": [e.understood_as for e in shown],
        "Answered by": [SOURCE_NAMES.get(e.answered_by, e.answered_by) for e in shown],
        "Rows": [e.row_count for e in shown],
    }
)
event = st.dataframe(table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row")

selected_rows = event.selection.rows
if selected_rows:
    entry = shown[selected_rows[0]]
    with st.container(border=True):
        st.markdown(f"**Question:** {plain(entry.question)}")
        st.caption(f"Asked at {entry.asked_at} · Understood as: {plain(entry.understood_as)}")
        st.code(entry.sql, language="sql")
        if st.button("Run this SQL again on the current data", icon=":material/replay:"):
            try:
                result = run_query(entry.sql)  # validated again: the saved file could have been changed
            except (UnsafeQueryError, QueryExecutionError) as problem:
                st.error(f"Could not run it: {problem}")
            else:
                st.dataframe(result.df, hide_index=True, width="stretch")
                if result.truncated:
                    st.caption(f"Only the first {config.SQL_MAX_ROWS} rows are shown.")

with st.expander("Clear history"):
    st.write("This deletes every saved question on this computer. It cannot be undone.")
    sure = st.checkbox("Yes, I want to delete the whole history")
    if st.button("Delete history", type="primary", disabled=not sure):
        clear_history(history_db_path())
        st.rerun()
