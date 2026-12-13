"""Where the Analysis History of THIS visitor is kept.

- On your own computer: one file, data/processed/history.sqlite.
- On a public demo (setting INSIGHTIQ_PUBLIC_DEMO=true): a separate temporary file
  for each browser session, so visitors never see or delete each other's questions.
"""

import tempfile
import uuid
from pathlib import Path

import streamlit as st

import config
from src.analytics.history import HISTORY_DB_PATH


def history_db_path() -> Path:
    if not config.PUBLIC_DEMO:
        return HISTORY_DB_PATH
    if "history_file" not in st.session_state:
        name = f"insightiq_history_{uuid.uuid4().hex}.sqlite"  # random: one visitor cannot guess another's file
        st.session_state["history_file"] = str(Path(tempfile.gettempdir()) / name)
    return Path(st.session_state["history_file"])
