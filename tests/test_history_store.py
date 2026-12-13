"""On a public demo every visitor must get a private history file."""

from streamlit.testing.v1 import AppTest

import config
from src.analytics.history import HISTORY_DB_PATH


def show_history_path():
    import streamlit as st

    from ui.history_store import history_db_path

    st.write(str(history_db_path()))


def path_seen_by(app: AppTest) -> str:
    return app.run().markdown[0].value


def test_on_your_own_computer_history_is_the_normal_file(monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_DEMO", False)
    assert path_seen_by(AppTest.from_function(show_history_path)) == str(HISTORY_DB_PATH)


def test_on_a_public_demo_each_visitor_gets_their_own_file(monkeypatch):
    monkeypatch.setattr(config, "PUBLIC_DEMO", True)
    visitor_a = AppTest.from_function(show_history_path)
    visitor_b = AppTest.from_function(show_history_path)

    path_a, path_b = path_seen_by(visitor_a), path_seen_by(visitor_b)
    assert path_a != path_b
    assert str(HISTORY_DB_PATH) not in (path_a, path_b)
    assert path_seen_by(visitor_a) == path_a  # stays the same for the whole session
