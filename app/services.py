"""Shared actions used by the bot, the API and the nightly job.

Keeping them here means the Telegram bot, FastAPI and Airflow all behave
the same way instead of each having its own copy of the logic.
"""

import sqlite3

from app.db import repo
from app.llm.lesson import generate_lesson


def todays_lesson(conn: sqlite3.Connection, chat_id: int, regenerate: bool = False) -> tuple[sqlite3.Row, str]:
    """Return (curriculum row, lesson text) for the learner's current day.

    Uses the saved lesson if there is one, so asking twice costs one LLM call.
    """
    day_row = repo.get_today(conn, chat_id)
    if day_row is None:
        raise ValueError(f"Unknown learner {chat_id}; send /start first.")

    if not regenerate:
        saved = repo.get_lesson(conn, chat_id, day_row["day"])
        if saved:
            return day_row, saved

    weak = [r["topic"] for r in repo.weak_topics(conn, chat_id)]
    text = generate_lesson(
        day_row["day"], day_row["topic"], day_row["focus"], day_row["difficulty"], weak
    )
    repo.save_lesson(conn, chat_id, day_row["day"], text)
    return day_row, text


def split_message(text: str, limit: int = 4000) -> list[str]:
    """Telegram allows 4096 characters per message; split on line breaks."""
    parts, current = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:  # a single giant line: hard-cut it
            parts.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) > limit:
            parts.append(current)
            current = ""
        current += line
    if current.strip():
        parts.append(current)
    return parts
