"""Shared actions used by the bot, the API and the nightly job.

Keeping them here means the Telegram bot, FastAPI and Airflow all behave
the same way instead of each having its own copy of the logic.
"""

import re
import sqlite3

from app.db import repo
from app.db.curriculum import TOTAL_DAYS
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
    text = to_plain(generate_lesson(
        day_row["day"], day_row["topic"], day_row["focus"], day_row["difficulty"], weak
    ))
    repo.save_lesson(conn, chat_id, day_row["day"], text)
    return day_row, text


def tutor_reply(conn: sqlite3.Connection, chat_id: int, text: str) -> str:
    """Run one message through the tutor agent and remember both sides."""
    from app.agent.graph import tutor  # imported here so lessons work without LangGraph loaded

    history = repo.recent_messages(conn, chat_id)
    result = tutor.invoke({"conn": conn, "chat_id": chat_id, "text": text, "history": history})
    reply = to_plain(result["reply"])
    repo.add_message(conn, chat_id, "user", text)
    repo.add_message(conn, chat_id, "assistant", reply)
    return reply


def start_quiz(conn: sqlite3.Connection, chat_id: int) -> str:
    """Ask one quiz question on today's topic; the next message is graded."""
    from app.agent.prompts import QUIZ_ASK
    from app.llm.client import chat

    day_row = repo.get_today(conn, chat_id)
    question = to_plain(chat(
        QUIZ_ASK.format(topic=day_row["topic"], focus=day_row["focus"], difficulty=day_row["difficulty"]),
        "Ask me a quiz question.",
        max_tokens=300,
        temperature=0.8,  # a little variety, so repeat quizzes differ
    ))
    repo.set_quiz(conn, chat_id, question)
    return question


def finish_day(conn: sqlite3.Connection, chat_id: int) -> tuple[bool, sqlite3.Row]:
    """Move to the next day. Returns (already_finished_plan, new day's row)."""
    before = repo.get_today(conn, chat_id)["day"]
    repo.advance_day(conn, chat_id)
    repo.finish_problem(conn, chat_id)
    repo.set_quiz(conn, chat_id, None)
    return before == TOTAL_DAYS, repo.get_today(conn, chat_id)


def progress_text(conn: sqlite3.Connection, chat_id: int) -> str:
    """The /progress message: where you are and how you're doing."""
    day = repo.get_today(conn, chat_id)
    s = repo.stats(conn, chat_id)
    done = day["day"] - 1
    filled = round(10 * done / TOTAL_DAYS)
    bar = "▓" * filled + "░" * (10 - filled)
    lines = [
        "📈 Your progress",
        f"Day {day['day']}/{TOTAL_DAYS}  {bar}  {done} days done",
        f"Today: {day['topic']}",
        "",
    ]
    if s["attempts"]:
        rate = round(100 * s["solved"] / s["attempts"])
        lines += [
            f"Attempts: {s['attempts']} ({s['solved']} solved, {s['partial']} partial, {s['failed']} not yet)",
            f"Solve rate: {rate}%",
            f"Hints used: {s['hints']}",
            f"Topics practised: {s['topics']}",
        ]
    else:
        lines.append("No attempts yet. Paste a solution or try /quiz to get started.")
    return "\n".join(lines)


def weak_text(conn: sqlite3.Connection, chat_id: int) -> str:
    """The /weak message: topics to revisit, worst first."""
    weak = repo.weak_topics(conn, chat_id)
    if not weak:
        return "No weak topics right now. 💪 Keep solving and I'll flag anything you struggle with."
    lines = ["🎯 Topics to revisit:"]
    for row in weak:
        lines.append(
            f"- {row['topic']}: {round(100 * row['solve_rate'])}% solved, "
            f"{row['avg_hints']:.1f} hints on average ({row['attempts']} attempts)"
        )
    lines.append("\nI mention these in your lessons, so they come up again.")
    return "\n".join(lines)


_FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)


def to_plain(text: str) -> str:
    """Strip the Markdown models add anyway, since Telegram shows it as raw symbols.

    Code fences become 4-space indented blocks; **bold**, `code` and
    # headings lose their markers.
    """
    text = _FENCE.sub(lambda m: "\n".join("    " + line for line in m.group(1).rstrip("\n").splitlines()) + "\n", text)
    text = text.replace("```", "")
    text = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), text)
    text = re.sub(r"`([^`\n]+)`", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^(\s*)\* ", r"\1- ", text, flags=re.MULTILINE)
    return re.sub(r"[ \t]+$", "", text, flags=re.MULTILINE).strip()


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
