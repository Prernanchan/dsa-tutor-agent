"""SQLite connection and schema.

Plain sqlite3 (built into Python) so every query is visible SQL.
When we move to PostgreSQL later, only this file and the SQL dialect change.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.config import DATABASE_URL

PROJECT_ROOT = Path(__file__).resolve().parents[2]

SCHEMA = """
CREATE TABLE IF NOT EXISTS curriculum (
    day         INTEGER PRIMARY KEY,          -- 1..28
    topic       TEXT NOT NULL,                -- e.g. "BFS"
    focus       TEXT NOT NULL,                -- what the lesson should cover
    difficulty  TEXT NOT NULL CHECK (difficulty IN ('easy', 'medium', 'hard'))
);

CREATE TABLE IF NOT EXISTS progress (
    chat_id         INTEGER PRIMARY KEY,      -- Telegram chat = one learner
    name            TEXT,
    current_day     INTEGER NOT NULL DEFAULT 1 REFERENCES curriculum(day),
    started_at      TEXT NOT NULL DEFAULT (datetime('now')),
    last_lesson_at  TEXT                      -- set when a lesson is sent
);

CREATE TABLE IF NOT EXISTS attempts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL REFERENCES progress(chat_id),
    day         INTEGER NOT NULL REFERENCES curriculum(day),
    problem     TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('solved', 'partial', 'failed')),
    hints_used  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_attempts_chat ON attempts(chat_id);

CREATE TABLE IF NOT EXISTS lessons (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL REFERENCES progress(chat_id),
    day         INTEGER NOT NULL REFERENCES curriculum(day),
    content     TEXT NOT NULL,                -- the generated lesson
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (chat_id, day)                     -- one lesson per learner per day
);

-- What the learner is in the middle of right now (one row per learner).
CREATE TABLE IF NOT EXISTS sessions (
    chat_id         INTEGER PRIMARY KEY REFERENCES progress(chat_id),
    active_problem  INTEGER,                  -- 1..3 from today's lesson, NULL = none yet
    hints_used      INTEGER NOT NULL DEFAULT 0,
    quiz_question   TEXT,                     -- set while a quiz waits for an answer
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Recent chat, so the tutor remembers what was just said.
CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL REFERENCES progress(chat_id),
    role        TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id);
"""


def db_path(url: str = DATABASE_URL) -> Path:
    """Turn 'sqlite:///data/tutor.db' into an absolute file path."""
    prefix = "sqlite:///"
    if not url.startswith(prefix):
        raise ValueError(f"Only sqlite URLs are supported for now, got: {url}")
    path = Path(url[len(prefix):])
    return path if path.is_absolute() else PROJECT_ROOT / path


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Open the database. Rows behave like dicts: row["topic"]."""
    path = path or db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")  # SQLite has them off by default
    return conn


@contextmanager
def session(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open, commit and always close a connection: `with session() as conn:`.

    (sqlite3's own `with connect()` commits but never closes, which leaks
    connections in a long-running bot.)
    """
    conn = connect(path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(conn: sqlite3.Connection) -> None:
    """Create tables if they don't exist (safe to run many times)."""
    conn.executescript(SCHEMA)
    conn.commit()
