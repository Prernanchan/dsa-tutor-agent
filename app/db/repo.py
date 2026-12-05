"""All reads and writes the rest of the app needs.

Other files call these functions and never write SQL themselves.
The SQL here is kept portable: it runs on both SQLite and PostgreSQL.
"""

import secrets
from typing import Any

from app.db.curriculum import TOTAL_DAYS
from app.db.database import Conn

Row = Any  # sqlite3.Row or a dict; both support row["column"]


# ---- learners ----

def get_or_create_learner(conn: Conn, chat_id: int, name: str = "") -> Row:
    """Return the learner's progress row, creating it (day 1) on first contact."""
    conn.execute(
        "INSERT INTO progress (chat_id, name) VALUES (?, ?) ON CONFLICT(chat_id) DO NOTHING",
        (chat_id, name),
    )
    conn.commit()
    return get_learner(conn, chat_id)


def get_learner(conn: Conn, chat_id: int) -> Row | None:
    return conn.execute("SELECT * FROM progress WHERE chat_id = ?", (chat_id,)).fetchone()


def get_today(conn: Conn, chat_id: int) -> Row | None:
    """Today's curriculum row for this learner (topic, focus, difficulty, day)."""
    return conn.execute(
        """
        SELECT c.* FROM progress p
        JOIN curriculum c ON c.day = p.current_day
        WHERE p.chat_id = ?
        """,
        (chat_id,),
    ).fetchone()


def advance_day(conn: Conn, chat_id: int) -> int:
    """Move to the next day (stays on the last day once finished). Returns the new day."""
    conn.execute(
        """
        UPDATE progress
        SET current_day = CASE WHEN current_day < ? THEN current_day + 1 ELSE ? END,
            last_lesson_at = CURRENT_TIMESTAMP
        WHERE chat_id = ?
        """,
        (TOTAL_DAYS, TOTAL_DAYS, chat_id),
    )
    conn.commit()
    return get_learner(conn, chat_id)["current_day"]


def delete_learner(conn: Conn, chat_id: int) -> None:
    """Forget everything about this learner (/reset)."""
    for table in ("attempts", "lessons", "sessions", "messages", "usage", "progress"):
        conn.execute(f"DELETE FROM {table} WHERE chat_id = ?", (chat_id,))
    conn.commit()


# ---- nightly lesson settings ----

def set_lesson_time(conn: Conn, chat_id: int, hhmm: str | None, timezone: str | None = None) -> None:
    """Set the nightly lesson time ('21:00'), or None to turn it off."""
    if timezone:
        conn.execute(
            "UPDATE progress SET lesson_time = ?, timezone = ? WHERE chat_id = ?",
            (hhmm, timezone, chat_id),
        )
    else:
        conn.execute("UPDATE progress SET lesson_time = ? WHERE chat_id = ?", (hhmm, chat_id))
    conn.commit()


def learners_with_lesson_time(conn: Conn) -> list[Row]:
    """Everyone who turned on nightly lessons."""
    return conn.execute(
        "SELECT chat_id, name, lesson_time, timezone, last_auto_date FROM progress "
        "WHERE lesson_time IS NOT NULL"
    ).fetchall()


def mark_auto_sent(conn: Conn, chat_id: int, local_date: str) -> None:
    conn.execute("UPDATE progress SET last_auto_date = ? WHERE chat_id = ?", (local_date, chat_id))
    conn.commit()


# ---- dashboard link ----

def dashboard_token(conn: Conn, chat_id: int) -> str:
    """The learner's secret dashboard token, created on first use."""
    token = get_learner(conn, chat_id)["dashboard_token"]
    if not token:
        token = secrets.token_urlsafe(24)
        conn.execute("UPDATE progress SET dashboard_token = ? WHERE chat_id = ?", (token, chat_id))
        conn.commit()
    return token


def learner_by_token(conn: Conn, token: str) -> Row | None:
    if not token:
        return None
    return conn.execute("SELECT * FROM progress WHERE dashboard_token = ?", (token,)).fetchone()


def new_dashboard_token(conn: Conn, chat_id: int) -> str:
    """Replace the token, so an old shared link stops working."""
    token = secrets.token_urlsafe(24)
    conn.execute("UPDATE progress SET dashboard_token = ? WHERE chat_id = ?", (token, chat_id))
    conn.commit()
    return token


# ---- attempts and lessons ----

def record_attempt(
    conn: Conn,
    chat_id: int,
    day: int,
    problem: str,
    status: str,
    hints_used: int = 0,
) -> int:
    """Save one problem attempt. status: 'solved', 'partial' or 'failed'."""
    row = conn.execute(
        """
        INSERT INTO attempts (chat_id, day, problem, status, hints_used)
        VALUES (?, ?, ?, ?, ?)
        RETURNING id
        """,
        (chat_id, day, problem, status, hints_used),
    ).fetchone()
    conn.commit()
    return row["id"]


def recent_attempts(conn: Conn, chat_id: int, limit: int = 10) -> list[Row]:
    return conn.execute(
        """
        SELECT a.day, c.topic, a.problem, a.status, a.hints_used, a.created_at
        FROM attempts a JOIN curriculum c ON c.day = a.day
        WHERE a.chat_id = ?
        ORDER BY a.id DESC
        LIMIT ?
        """,
        (chat_id, limit),
    ).fetchall()


def get_lesson(conn: Conn, chat_id: int, day: int) -> str | None:
    """The saved lesson for this day, or None if not generated yet."""
    row = conn.execute(
        "SELECT content FROM lessons WHERE chat_id = ? AND day = ?", (chat_id, day)
    ).fetchone()
    return row["content"] if row else None


def save_lesson(conn: Conn, chat_id: int, day: int, content: str) -> None:
    """Store (or replace) the lesson for this day."""
    conn.execute(
        """
        INSERT INTO lessons (chat_id, day, content) VALUES (?, ?, ?)
        ON CONFLICT(chat_id, day) DO UPDATE SET
            content = excluded.content, created_at = CURRENT_TIMESTAMP
        """,
        (chat_id, day, content),
    )
    conn.commit()


# ---- the learner's working state ----

def get_session(conn: Conn, chat_id: int) -> Row:
    """The learner's working state (active problem, hints used, open quiz)."""
    conn.execute(
        "INSERT INTO sessions (chat_id) VALUES (?) ON CONFLICT(chat_id) DO NOTHING", (chat_id,)
    )
    conn.commit()
    return conn.execute("SELECT * FROM sessions WHERE chat_id = ?", (chat_id,)).fetchone()


def set_active_problem(conn: Conn, chat_id: int, problem: int) -> None:
    """Start working on problem N of today's lesson (hint count starts again)."""
    get_session(conn, chat_id)
    conn.execute(
        """
        UPDATE sessions SET active_problem = ?, hints_used = 0, updated_at = CURRENT_TIMESTAMP
        WHERE chat_id = ?
        """,
        (problem, chat_id),
    )
    conn.commit()


def add_hint(conn: Conn, chat_id: int) -> int:
    """Count one more hint on the active problem. Returns the new count."""
    get_session(conn, chat_id)
    conn.execute(
        "UPDATE sessions SET hints_used = hints_used + 1, updated_at = CURRENT_TIMESTAMP WHERE chat_id = ?",
        (chat_id,),
    )
    conn.commit()
    return get_session(conn, chat_id)["hints_used"]


def finish_problem(conn: Conn, chat_id: int) -> None:
    """After a review: clear the active problem and its hint count."""
    get_session(conn, chat_id)
    conn.execute(
        """
        UPDATE sessions SET active_problem = NULL, hints_used = 0, updated_at = CURRENT_TIMESTAMP
        WHERE chat_id = ?
        """,
        (chat_id,),
    )
    conn.commit()


def set_quiz(conn: Conn, chat_id: int, question: str | None) -> None:
    """Store the open quiz question, or clear it with None."""
    get_session(conn, chat_id)
    conn.execute(
        "UPDATE sessions SET quiz_question = ?, updated_at = CURRENT_TIMESTAMP WHERE chat_id = ?",
        (question, chat_id),
    )
    conn.commit()


def add_message(conn: Conn, chat_id: int, role: str, content: str) -> None:
    """Save one chat turn. role: 'user' or 'assistant'."""
    conn.execute(
        "INSERT INTO messages (chat_id, role, content) VALUES (?, ?, ?)", (chat_id, role, content)
    )
    conn.commit()


def recent_messages(conn: Conn, chat_id: int, limit: int = 6) -> list[dict]:
    """The last few chat turns, oldest first, ready to send to the LLM."""
    rows = conn.execute(
        "SELECT role, content FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
        (chat_id, limit),
    ).fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


# ---- AI usage (quota) ----

def calls_today(conn: Conn, chat_id: int, day: str) -> int:
    row = conn.execute(
        "SELECT calls FROM usage WHERE chat_id = ? AND day = ?", (chat_id, day)
    ).fetchone()
    return row["calls"] if row else 0


def count_call(conn: Conn, chat_id: int, day: str) -> None:
    """Add one AI call for this learner and one to the everyone-total (chat_id 0)."""
    for who in (chat_id, 0):
        conn.execute(
            """
            INSERT INTO usage (chat_id, day, calls) VALUES (?, ?, 1)
            ON CONFLICT(chat_id, day) DO UPDATE SET calls = usage.calls + 1
            """,
            (who, day),
        )
    conn.commit()


# ---- stats ----

def stats(conn: Conn, chat_id: int) -> Row:
    """Totals for /progress: attempts by status, hints, and topics practised."""
    return conn.execute(
        """
        SELECT
            COUNT(*)                                                     AS attempts,
            COALESCE(SUM(CASE WHEN a.status = 'solved'  THEN 1 ELSE 0 END), 0) AS solved,
            COALESCE(SUM(CASE WHEN a.status = 'partial' THEN 1 ELSE 0 END), 0) AS partial,
            COALESCE(SUM(CASE WHEN a.status = 'failed'  THEN 1 ELSE 0 END), 0) AS failed,
            COALESCE(SUM(a.hints_used), 0)                               AS hints,
            COUNT(DISTINCT c.topic)                                      AS topics
        FROM attempts a
        JOIN curriculum c ON c.day = a.day
        WHERE a.chat_id = ?
        """,
        (chat_id,),
    ).fetchone()


def topic_scores(conn: Conn, chat_id: int) -> list[Row]:
    """Per-topic results in curriculum order, for the dashboard chart."""
    return conn.execute(
        """
        SELECT
            c.day, c.topic,
            COUNT(*)                                                     AS attempts,
            SUM(CASE WHEN a.status = 'solved'  THEN 1 ELSE 0 END)        AS solved,
            SUM(CASE WHEN a.status = 'partial' THEN 1 ELSE 0 END)        AS partial,
            SUM(CASE WHEN a.status = 'failed'  THEN 1 ELSE 0 END)        AS failed,
            AVG(a.hints_used * 1.0)                                      AS avg_hints
        FROM attempts a
        JOIN curriculum c ON c.day = a.day
        WHERE a.chat_id = ?
        GROUP BY c.day, c.topic
        ORDER BY c.day
        """,
        (chat_id,),
    ).fetchall()


def weak_topics(conn: Conn, chat_id: int, limit: int = 3) -> list[Row]:
    """Topics you struggle with, worst first.

    Score per topic = share of attempts not solved + 0.2 per average hint used.
    A topic counts as weak if it solved under 60% or needed 2+ hints on average.
    """
    return conn.execute(
        """
        SELECT * FROM (
            SELECT
                c.topic,
                COUNT(*)                                             AS attempts,
                AVG(CASE WHEN a.status = 'solved' THEN 1.0 ELSE 0 END) AS solve_rate,
                AVG(a.hints_used * 1.0)                              AS avg_hints
            FROM attempts a
            JOIN curriculum c ON c.day = a.day
            WHERE a.chat_id = ?
            GROUP BY c.topic
        ) t
        WHERE solve_rate < 0.6 OR avg_hints >= 2
        ORDER BY (1 - solve_rate) + 0.2 * avg_hints DESC
        LIMIT ?
        """,
        (chat_id, limit),
    ).fetchall()
