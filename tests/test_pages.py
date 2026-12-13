"""Smoke tests: every page of the app opens without an error.

AppTest runs the real Streamlit pages without a browser. If the analytics database
is missing (for example on GitHub Actions), pages must show a helpful message instead
of crashing, so these tests pass either way.
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.analytics import history

ROOT = Path(__file__).resolve().parent.parent
PAGES = {  # page file -> words its title must contain
    "ui/overview.py": "Overview",
    "ui/workspace.py": "Data Workspace",
    "ui/data_quality.py": "Data Quality",
    "ui/cleaning.py": "Data Cleaning",
    "ui/ai_analyst.py": "AI Analyst",
    "ui/history.py": "Analysis History",
    "ui/predictive.py": "Predictive Analytics",
}


def open_page(page: str) -> AppTest:
    """Start the whole app (so the menu and page links exist), then go to one page."""
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120).run()
    return app.switch_page(page).run()


@pytest.mark.parametrize("page, title", PAGES.items())
def test_page_opens_without_error(page, title):
    app = open_page(page)
    assert not app.exception, [e.value for e in app.exception]
    assert title in app.title[0].value  # we really reached this page, not just the home page


def test_ai_analyst_answers_a_question_end_to_end(monkeypatch):
    saved = []
    # Never write to the real history file from a test.
    monkeypatch.setattr(history, "save_entry", lambda *args, **kwargs: saved.append(args))
    app = open_page("ui/ai_analyst.py")
    if not app.text_input:
        pytest.skip("Analytics database not built on this machine.")
    app.text_input[0].input("How many orders are in each status?").run()
    assert not app.exception, [e.value for e in app.exception]
    assert any("SELECT" in block.value for block in app.code)  # the SQL is always shown
    assert saved and saved[0][0] == "How many orders are in each status?"
