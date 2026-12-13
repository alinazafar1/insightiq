"""Tests for the saved analysis history (a temporary SQLite file per test)."""

import sqlite3
from datetime import datetime

import pytest

from src.analytics import history
from src.analytics.history import clear_history, load_history, save_entry

SQL = "SELECT 1 AS one"


@pytest.fixture
def db(tmp_path):
    return tmp_path / "history.sqlite"


def save(db, question, when=datetime(2026, 12, 12, 10, 0, 0)):
    save_entry(question, "Orders by status", "rules", 8, SQL, db_path=db, asked_at=when)


def test_nothing_asked_yet_means_empty_history(db):
    assert load_history(db_path=db) == []
    assert not db.exists()  # reading must not create the file


def test_entries_come_back_newest_first_with_all_details(db):
    save(db, "first question")
    save(db, "second question")
    entries = load_history(db_path=db)
    assert [e.question for e in entries] == ["second question", "first question"]
    newest = entries[0]
    assert (newest.asked_at, newest.understood_as, newest.answered_by, newest.row_count, newest.sql) == (
        "2026-12-12 10:00:00",
        "Orders by status",
        "rules",
        8,
        SQL,
    )


def test_history_survives_a_new_connection(db):
    save(db, "still here after a restart?")
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM history").fetchone()[0] == 1


def test_a_malicious_question_is_stored_as_plain_text(db):
    nasty = "'); DROP TABLE history; --"
    save(db, nasty)
    save(db, "next question")
    assert [e.question for e in load_history(db_path=db)] == ["next question", nasty]


def test_only_the_newest_entries_are_kept(db, monkeypatch):
    monkeypatch.setattr(history, "MAX_ENTRIES", 3)
    for n in range(5):
        save(db, f"question {n}")
    assert [e.question for e in load_history(db_path=db)] == ["question 4", "question 3", "question 2"]


def test_long_questions_are_cut_and_line_breaks_removed(db):
    save(db, "word\n" * 300)
    question = load_history(db_path=db)[0].question
    assert len(question) == history.MAX_QUESTION_CHARS
    assert "\n" not in question


def test_limit_and_clear(db):
    for n in range(4):
        save(db, f"question {n}")
    assert len(load_history(limit=2, db_path=db)) == 2
    clear_history(db_path=db)
    assert load_history(db_path=db) == []
