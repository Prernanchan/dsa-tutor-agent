"""Database connection and schema, for SQLite (local, tests) and PostgreSQL (hosted).

The rest of the app writes plain SQL with "?" placeholders and calls
conn.execute(...). The Conn wrapper below turns "?" into "%s" for Postgres,
so the same queries run on both. Pick the database with DATABASE_URL:
    sqlite:///data/tutor.db            (default, a local file)
    postgresql://user:pass@host/db     (e.g. Supabase)
"""

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app.config import DATABASE_URL

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# {id} is the auto-increment primary key, which differs between the two.
SCHEMA = """
CREATE TABLE IF NOT EXISTS curriculum (
    day         INTEGER PRIMARY KEY,          -- 1..28
    topic       TEXT NOT NULL,                -- e.g. "BFS"
    focus       TEXT NOT NULL,                -- what the lesson should cover
    difficulty  TEXT NOT NULL CHECK (difficulty IN ('easy', 'medium', 'hard'))
);

CREATE TABLE IF NOT EXISTS progress (
    chat_id         BIGINT PRIMARY KEY,       -- Telegram chat = one learner
    name            TEXT,
    current_day     INTEGER NOT NULL DEFAULT 1 REFERENCES curriculum(day),
    started_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_lesson_at  TEXT,                     -- set when the learner moves on a day
    lesson_time     TEXT,                     -- 'HH:MM' for the nightly lesson, NULL = off
    timezone        TEXT NOT NULL DEFAULT 'Asia/Kolkata',
    last_auto_date  TEXT,                     -- local date the nightly lesson was last sent
    dashboard_token TEXT UNIQUE               -- secret part of the dashboard link
);

CREATE TABLE IF NOT EXISTS attempts (
    id          {id},
    chat_id     BIGINT NOT NULL REFERENCES progress(chat_id) ON DELETE CASCADE,
    day         INTEGER NOT NULL REFERENCES curriculum(day),
    problem     TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('solved', 'partial', 'failed')),
    hints_used  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_attempts_chat ON attempts(chat_id);

CREATE TABLE IF NOT EXISTS lessons (
    id          {id},
    chat_id     BIGINT NOT NULL REFERENCES progress(chat_id) ON DELETE CASCADE,
    day         INTEGER NOT NULL REFERENCES curriculum(day),
    content     TEXT NOT NULL,                -- the generated lesson
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (chat_id, day)                     -- one lesson per learner per day
);

-- What the learner is in the middle of right now (one row per learner).
CREATE TABLE IF NOT EXISTS sessions (
    chat_id         BIGINT PRIMARY KEY REFERENCES progress(chat_id) ON DELETE CASCADE,
    active_problem  INTEGER,                  -- 1..3 from today's lesson, NULL = none yet
    hints_used      INTEGER NOT NULL DEFAULT 0,
    quiz_question   TEXT,                     -- set while a quiz waits for an answer
    updated_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Recent chat, so the tutor remembers what was just said.
CREATE TABLE IF NOT EXISTS messages (
    id          {id},
    chat_id     BIGINT NOT NULL REFERENCES progress(chat_id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id);

-- AI calls per learner per day, to share the Groq quota fairly.
-- chat_id 0 holds the total for everyone.
CREATE TABLE IF NOT EXISTS usage (
    chat_id     BIGINT NOT NULL,
    day         TEXT NOT NULL,                -- UTC date, 'YYYY-MM-DD'
    calls       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (chat_id, day)
);
"""

AUTO_ID = {"sqlite": "INTEGER PRIMARY KEY AUTOINCREMENT", "postgres": "BIGSERIAL PRIMARY KEY"}

# Columns added after the first release: (table, column, definition).
# init_db adds any that an older database is missing.
ADDED_COLUMNS = [
    ("progress", "lesson_time", "TEXT"),
    ("progress", "timezone", "TEXT NOT NULL DEFAULT 'Asia/Kolkata'"),
    ("progress", "last_auto_date", "TEXT"),
    ("progress", "dashboard_token", "TEXT"),
]


class Conn:
    """A thin wrapper so SQLite and Postgres look the same to the app.

    Rows come back as mappings: row["topic"] works on both.
    """

    def __init__(self, raw: Any, dialect: str):
        self.raw = raw
        self.dialect = dialect

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.dialect == "postgres" else sql

    def execute(self, sql: str, params: Iterable = ()):
        return self.raw.execute(self._sql(sql), tuple(params))

    def executemany(self, sql: str, rows: Iterable[Iterable]) -> None:
        if self.dialect == "postgres":
            with self.raw.cursor() as cur:
                cur.executemany(self._sql(sql), [tuple(r) for r in rows])
        else:
            self.raw.executemany(sql, rows)

    def executescript(self, script: str) -> None:
        if self.dialect == "postgres":
            self.raw.execute(script)
        else:
            self.raw.executescript(script)

    def commit(self) -> None:
        self.raw.commit()

    def rollback(self) -> None:
        self.raw.rollback()

    def close(self) -> None:
        self.raw.close()


def dialect_of(url: str = DATABASE_URL) -> str:
    if url.startswith("sqlite:///"):
        return "sqlite"
    if url.startswith(("postgresql://", "postgres://")):
        return "postgres"
    raise ValueError(f"DATABASE_URL must start with sqlite:/// or postgresql://, got: {url[:20]}...")


def db_path(url: str = DATABASE_URL) -> Path:
    """Turn 'sqlite:///data/tutor.db' into an absolute file path."""
    path = Path(url[len("sqlite:///"):])
    return path if path.is_absolute() else PROJECT_ROOT / path


def connect(target: Path | str | None = None) -> Conn:
    """Open the database.

    target: a SQLite file path (tests), a database URL, or None for DATABASE_URL.
    """
    url = target if isinstance(target, str) else DATABASE_URL
    if isinstance(target, Path) or dialect_of(url) == "sqlite":
        path = target if isinstance(target, Path) else db_path(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = sqlite3.connect(path)
        raw.row_factory = sqlite3.Row
        raw.execute("PRAGMA foreign_keys = ON")  # SQLite has them off by default
        return Conn(raw, "sqlite")

    import psycopg  # only needed when running on Postgres
    from psycopg.rows import dict_row

    # prepare_threshold=None: works behind Supabase's connection pooler too.
    raw = psycopg.connect(url, row_factory=dict_row, prepare_threshold=None, connect_timeout=15)
    return Conn(raw, "postgres")


@contextmanager
def session(target: Path | str | None = None) -> Iterator[Conn]:
    """Open, commit and always close a connection: `with session() as conn:`.

    (sqlite3's own `with connect()` commits but never closes, which leaks
    connections in a long-running bot.)
    """
    conn = connect(target)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _columns(conn: Conn, table: str) -> set[str]:
    if conn.dialect == "sqlite":
        return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ?", (table,)
    ).fetchall()
    return {r["column_name"] for r in rows}


def init_db(conn: Conn) -> None:
    """Create tables and add any missing columns (safe to run many times)."""
    conn.executescript(SCHEMA.replace("{id}", AUTO_ID[conn.dialect]))
    for table, column, definition in ADDED_COLUMNS:
        if column not in _columns(conn, table):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_progress_token ON progress(dashboard_token)"
    )
    conn.commit()
