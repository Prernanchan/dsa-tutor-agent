"""All reads and writes the rest of the app needs.

Other files call these functions and never write SQL themselves.
"""

import sqlite3

from app.db.curriculum import TOTAL_DAYS


def get_or_create_learner(conn: sqlite3.Connection, chat_id: int, name: str = "") -> sqlite3.Row:
    """Return the learner's progress row, creating it (day 1) on first contact."""
    conn.execute(
        "INSERT INTO progress (chat_id, name) VALUES (?, ?) ON CONFLICT(chat_id) DO NOTHING",
        (chat_id, name),
    )
    conn.commit()
    return conn.execute("SELECT * FROM progress WHERE chat_id = ?", (chat_id,)).fetchone()


def get_today(conn: sqlite3.Connection, chat_id: int) -> sqlite3.Row | None:
    """Today's curriculum row for this learner (topic, focus, difficulty, day)."""
    return conn.execute(
        """
        SELECT c.* FROM progress p
        JOIN curriculum c ON c.day = p.current_day
        WHERE p.chat_id = ?
        """,
        (chat_id,),
    ).fetchone()


def advance_day(conn: sqlite3.Connection, chat_id: int) -> int:
    """Move to the next day (stays on the last day once finished). Returns the new day."""
    conn.execute(
        """
        UPDATE progress
        SET current_day = MIN(current_day + 1, ?), last_lesson_at = datetime('now')
        WHERE chat_id = ?
        """,
        (TOTAL_DAYS, chat_id),
    )
    conn.commit()
    return conn.execute(
        "SELECT current_day FROM progress WHERE chat_id = ?", (chat_id,)
    ).fetchone()["current_day"]


def record_attempt(
    conn: sqlite3.Connection,
    chat_id: int,
    day: int,
    problem: str,
    status: str,
    hints_used: int = 0,
) -> int:
    """Save one problem attempt. status: 'solved', 'partial' or 'failed'."""
    cur = conn.execute(
        """
        INSERT INTO attempts (chat_id, day, problem, status, hints_used)
        VALUES (?, ?, ?, ?, ?)
        """,
        (chat_id, day, problem, status, hints_used),
    )
    conn.commit()
    return cur.lastrowid


def get_lesson(conn: sqlite3.Connection, chat_id: int, day: int) -> str | None:
    """The saved lesson for this day, or None if not generated yet."""
    row = conn.execute(
        "SELECT content FROM lessons WHERE chat_id = ? AND day = ?", (chat_id, day)
    ).fetchone()
    return row["content"] if row else None


def save_lesson(conn: sqlite3.Connection, chat_id: int, day: int, content: str) -> None:
    """Store (or replace) the lesson for this day."""
    conn.execute(
        """
        INSERT INTO lessons (chat_id, day, content) VALUES (?, ?, ?)
        ON CONFLICT(chat_id, day) DO UPDATE SET
            content = excluded.content, created_at = datetime('now')
        """,
        (chat_id, day, content),
    )
    conn.commit()


def get_session(conn: sqlite3.Connection, chat_id: int) -> sqlite3.Row:
    """The learner's working state (active problem, hints used, open quiz)."""
    conn.execute(
        "INSERT INTO sessions (chat_id) VALUES (?) ON CONFLICT(chat_id) DO NOTHING", (chat_id,)
    )
    conn.commit()
    return conn.execute("SELECT * FROM sessions WHERE chat_id = ?", (chat_id,)).fetchone()


def set_active_problem(conn: sqlite3.Connection, chat_id: int, problem: int) -> None:
    """Start working on problem N of today's lesson (hint count starts again)."""
    get_session(conn, chat_id)
    conn.execute(
        """
        UPDATE sessions SET active_problem = ?, hints_used = 0, updated_at = datetime('now')
        WHERE chat_id = ?
        """,
        (problem, chat_id),
    )
    conn.commit()


def add_hint(conn: sqlite3.Connection, chat_id: int) -> int:
    """Count one more hint on the active problem. Returns the new count."""
    get_session(conn, chat_id)
    conn.execute(
        "UPDATE sessions SET hints_used = hints_used + 1, updated_at = datetime('now') WHERE chat_id = ?",
        (chat_id,),
    )
    conn.commit()
    return get_session(conn, chat_id)["hints_used"]


def finish_problem(conn: sqlite3.Connection, chat_id: int) -> None:
    """After a review: clear the active problem and its hint count."""
    get_session(conn, chat_id)
    conn.execute(
        """
        UPDATE sessions SET active_problem = NULL, hints_used = 0, updated_at = datetime('now')
        WHERE chat_id = ?
        """,
        (chat_id,),
    )
    conn.commit()


def set_quiz(conn: sqlite3.Connection, chat_id: int, question: str | None) -> None:
    """Store the open quiz question, or clear it with None."""
    get_session(conn, chat_id)
    conn.execute(
        "UPDATE sessions SET quiz_question = ?, updated_at = datetime('now') WHERE chat_id = ?",
        (question, chat_id),
    )
    conn.commit()


def add_message(conn: sqlite3.Connection, chat_id: int, role: str, content: str) -> None:
    """Save one chat turn. role: 'user' or 'assistant'."""
    conn.execute(
        "INSERT INTO messages (chat_id, role, content) VALUES (?, ?, ?)", (chat_id, role, content)
    )
    conn.commit()


def recent_messages(conn: sqlite3.Connection, chat_id: int, limit: int = 6) -> list[dict]:
    """The last few chat turns, oldest first, ready to send to the LLM."""
    rows = conn.execute(
        "SELECT role, content FROM messages WHERE chat_id = ? ORDER BY id DESC LIMIT ?",
        (chat_id, limit),
    ).fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def stats(conn: sqlite3.Connection, chat_id: int) -> sqlite3.Row:
    """Totals for /progress: attempts by status, hints, and topics practised."""
    return conn.execute(
        """
        SELECT
            COUNT(*)                                          AS attempts,
            COALESCE(SUM(a.status = 'solved'), 0)             AS solved,
            COALESCE(SUM(a.status = 'partial'), 0)            AS partial,
            COALESCE(SUM(a.status = 'failed'), 0)             AS failed,
            COALESCE(SUM(a.hints_used), 0)                    AS hints,
            COUNT(DISTINCT c.topic)                           AS topics
        FROM attempts a
        JOIN curriculum c ON c.day = a.day
        WHERE a.chat_id = ?
        """,
        (chat_id,),
    ).fetchone()


def weak_topics(conn: sqlite3.Connection, chat_id: int, limit: int = 3) -> list[sqlite3.Row]:
    """Topics you struggle with, worst first.

    Score per topic = share of attempts not solved + 0.2 per average hint used.
    A topic counts as weak if it solved under 60% or needed 2+ hints on average.
    """
    return conn.execute(
        """
        SELECT
            c.topic,
            COUNT(*)                                             AS attempts,
            AVG(CASE WHEN a.status = 'solved' THEN 1.0 ELSE 0 END) AS solve_rate,
            AVG(a.hints_used)                                    AS avg_hints
        FROM attempts a
        JOIN curriculum c ON c.day = a.day
        WHERE a.chat_id = ?
        GROUP BY c.topic
        HAVING solve_rate < 0.6 OR avg_hints >= 2
        ORDER BY (1 - solve_rate) + 0.2 * avg_hints DESC
        LIMIT ?
        """,
        (chat_id, limit),
    ).fetchall()
