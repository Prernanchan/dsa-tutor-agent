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
