"""Analysis history: every answered question is saved in a small local SQLite file.

Questions are typed by users, so they are untrusted text. They are only ever passed
to SQLite as parameters (the ? placeholders), never glued into the SQL, so a question
like "'); DROP TABLE history; --" is stored as plain text and does nothing.
The saved SQL is never trusted either: re-running it goes through the validator again.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import config

HISTORY_DB_PATH = config.PROCESSED_DATA_DIR / "history.sqlite"  # data/processed is in .gitignore
MAX_ENTRIES = 200  # older entries are deleted, so the file never grows forever
MAX_QUESTION_CHARS = 500

CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asked_at TEXT NOT NULL,
    question TEXT NOT NULL,
    understood_as TEXT NOT NULL,
    answered_by TEXT NOT NULL,
    row_count INTEGER NOT NULL,
    sql TEXT NOT NULL
)
"""


@dataclass(frozen=True)
class HistoryEntry:
    id: int
    asked_at: str  # "2026-12-12 21:05:09"
    question: str
    understood_as: str
    answered_by: str  # "rules" or "llm"
    row_count: int
    sql: str


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path, timeout=5)
    con.execute(CREATE_TABLE)
    return con


def save_entry(
    question: str,
    understood_as: str,
    answered_by: str,
    row_count: int,
    sql: str,
    db_path: Path = HISTORY_DB_PATH,
    asked_at: datetime | None = None,
) -> None:
    """Save one answered question and keep only the newest MAX_ENTRIES."""
    asked_at = asked_at or datetime.now()
    question = " ".join(question.split())[:MAX_QUESTION_CHARS]
    with closing(_connect(db_path)) as con, con:  # the second `con` commits (or rolls back) the changes
        con.execute(
            "INSERT INTO history (asked_at, question, understood_as, answered_by, row_count, sql) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (f"{asked_at:%Y-%m-%d %H:%M:%S}", question, understood_as, answered_by, int(row_count), sql),
        )
        con.execute(
            "DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT ?)",
            (MAX_ENTRIES,),
        )


def load_history(limit: int = MAX_ENTRIES, db_path: Path = HISTORY_DB_PATH) -> list[HistoryEntry]:
    """Newest first. A missing file just means nothing has been asked yet."""
    if not db_path.is_file():
        return []
    with closing(_connect(db_path)) as con:
        rows = con.execute(
            "SELECT id, asked_at, question, understood_as, answered_by, row_count, sql "
            "FROM history ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [HistoryEntry(*row) for row in rows]


def clear_history(db_path: Path = HISTORY_DB_PATH) -> None:
    if db_path.is_file():
        with closing(_connect(db_path)) as con, con:
            con.execute("DELETE FROM history")


if __name__ == "__main__":
    entries = load_history(limit=10)
    print(f"{len(entries)} saved questions (newest first):")
    for e in entries:
        print(f"  {e.asked_at}  [{e.answered_by}]  {e.question}  ->  {e.understood_as} ({e.row_count} rows)")
        