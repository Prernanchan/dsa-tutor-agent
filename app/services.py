"""Shared actions used by the bot, the API and the nightly job.

Keeping them here means the Telegram bot, FastAPI and Airflow all behave
the same way instead of each having its own copy of the logic.
"""

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app import config, quota
from app.db import repo
from app.db.database import Conn
from app.db.repo import Row
from app.db.curriculum import TOTAL_DAYS
from app.llm.lesson import generate_lesson


def todays_lesson(
    conn: Conn, chat_id: int, regenerate: bool = False, per_user: bool = True
) -> tuple[Row, str]:
    """Return (curriculum row, lesson text) for the learner's current day.

    Uses the saved lesson if there is one, so asking twice costs one LLM call.
    per_user=False for the nightly lesson (see quota.charge).
    """
    day_row = repo.get_today(conn, chat_id)
    if day_row is None:
        raise ValueError(f"Unknown learner {chat_id}; send /start first.")

    if not regenerate:
        saved = repo.get_lesson(conn, chat_id, day_row["day"])
        if saved:
            return day_row, saved

    quota.charge(conn, chat_id, per_user=per_user)
    weak = [r["topic"] for r in repo.weak_topics(conn, chat_id)]
    text = to_plain(generate_lesson(
        day_row["day"], day_row["topic"], day_row["focus"], day_row["difficulty"], weak
    ))
    repo.save_lesson(conn, chat_id, day_row["day"], text)
    return day_row, text


def tutor_reply(conn: Conn, chat_id: int, text: str) -> str:
    """Run one message through the tutor agent and remember both sides."""
    from app.agent.graph import tutor  # imported here so lessons work without LangGraph loaded

    history = repo.recent_messages(conn, chat_id)
    result = tutor.invoke({"conn": conn, "chat_id": chat_id, "text": text, "history": history})
    reply = to_plain(result["reply"])
    repo.add_message(conn, chat_id, "user", text)
    repo.add_message(conn, chat_id, "assistant", reply)
    return reply


def start_quiz(conn: Conn, chat_id: int) -> str:
    """Ask one quiz question on today's topic; the next message is graded."""
    from app.agent.prompts import QUIZ_ASK
    from app.llm.client import chat

    day_row = repo.get_today(conn, chat_id)
    quota.charge(conn, chat_id)
    question = to_plain(chat(
        QUIZ_ASK.format(topic=day_row["topic"], focus=day_row["focus"], difficulty=day_row["difficulty"]),
        "Ask me a quiz question.",
        max_tokens=300,
        temperature=0.8,  # a little variety, so repeat quizzes differ
    ))
    repo.set_quiz(conn, chat_id, question)
    return question


def finish_day(conn: Conn, chat_id: int) -> tuple[bool, Row]:
    """Move to the next day. Returns (already_finished_plan, new day's row)."""
    before = repo.get_today(conn, chat_id)["day"]
    repo.advance_day(conn, chat_id)
    repo.finish_problem(conn, chat_id)
    repo.set_quiz(conn, chat_id, None)
    return before == TOTAL_DAYS, repo.get_today(conn, chat_id)


def progress_text(conn: Conn, chat_id: int) -> str:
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


def weak_text(conn: Conn, chat_id: int) -> str:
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


# ---- nightly lessons (phase 7) ----

DEFAULT_TZ = "Asia/Kolkata"
_TIME = re.compile(r"^([01]?\d|2[0-3])[:.]([0-5]\d)$")


def parse_settime(args: list[str]) -> tuple[str | None, str | None]:
    """'/settime 21:00 Europe/London' -> ('21:00', 'Europe/London').

    Returns ('off', None) to turn off. Raises ValueError with a friendly message.
    """
    if not args:
        raise ValueError("Send a time, like /settime 21:00 (or /settime off).")
    if args[0].lower() in ("off", "stop", "none"):
        return "off", None
    match = _TIME.match(args[0])
    if not match:
        raise ValueError("I couldn't read that time. Use 24-hour HH:MM, like /settime 21:00.")
    hhmm = f"{int(match.group(1)):02d}:{match.group(2)}"
    tz = args[1] if len(args) > 1 else None
    if tz:
        try:
            ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(
                f"I don't know the timezone '{tz}'. Use a name like Asia/Kolkata, "
                "Europe/London or America/New_York."
            ) from None
    return hhmm, tz


def set_lesson_time(conn: Conn, chat_id: int, args: list[str], now: datetime | None = None) -> str:
    """Handle /settime; returns the reply text."""
    hhmm, tz = parse_settime(args)
    if hhmm == "off":
        repo.set_lesson_time(conn, chat_id, None)
        return "Nightly lessons are off. Send /settime 21:00 to turn them back on."
    repo.set_lesson_time(conn, chat_id, hhmm, tz)
    learner = repo.get_learner(conn, chat_id)
    local = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(learner["timezone"]))
    # Already past that time today? Start tomorrow instead of sending one right now.
    if local.strftime("%H:%M") >= hhmm:
        repo.mark_auto_sent(conn, chat_id, local.date().isoformat())
        start = "tomorrow"
    else:
        start = "today"
    return (
        f"⏰ Done! I'll send your lesson every day at {hhmm} ({learner['timezone']}), starting {start}.\n"
        "Each night you move on to the next day's topic. /settime off stops it."
    )


def due_for_nightly(conn: Conn, now: datetime | None = None) -> list[int]:
    """Chats whose lesson time has passed today (their time) and haven't had it yet."""
    now = now or datetime.now(timezone.utc)
    due = []
    for row in repo.learners_with_lesson_time(conn):
        try:
            local = now.astimezone(ZoneInfo(row["timezone"] or DEFAULT_TZ))
        except ZoneInfoNotFoundError:
            local = now.astimezone(ZoneInfo(DEFAULT_TZ))
        if local.strftime("%H:%M") >= row["lesson_time"] and row["last_auto_date"] != local.date().isoformat():
            due.append(row["chat_id"])
    return due


def nightly_lesson(conn: Conn, chat_id: int, now: datetime | None = None) -> str | None:
    """Build tonight's message for one learner and mark it sent.

    If they already had today's lesson, they move on to the next day first.
    Returns None when there is nothing to send (plan finished: nightly turns off).
    """
    now = now or datetime.now(timezone.utc)
    learner = repo.get_learner(conn, chat_id)
    local_date = now.astimezone(ZoneInfo(learner["timezone"] or DEFAULT_TZ)).date().isoformat()
    repo.mark_auto_sent(conn, chat_id, local_date)  # mark first: never send twice, even on errors

    day = repo.get_today(conn, chat_id)
    if repo.get_lesson(conn, chat_id, day["day"]):
        finished, day = finish_day(conn, chat_id)
        if finished:
            repo.set_lesson_time(conn, chat_id, None)
            return (f"🎉 You've finished all {TOTAL_DAYS} days! Nightly lessons are now off. "
                    "Use /quiz and /weak to keep reviewing.")
    day_row, text = todays_lesson(conn, chat_id, per_user=False)
    return f"🌙 Tonight's lesson\nDay {day_row['day']}/{TOTAL_DAYS}: {day_row['topic']}\n\n{text}"


# ---- privacy and dashboard ----

PRIVACY = """🔒 Privacy

What I store: your Telegram first name and chat ID, your progress, your attempts and hints, your lessons, and your last few messages (so I can follow the conversation).

Your messages are sent to Groq's AI to write replies. Nothing is sold or shared with anyone else.

Your dashboard link is private: anyone with it can see your progress, so don't post it publicly. /newlink makes a fresh one and turns off the old.

/reset deletes everything about you, permanently."""


def dashboard_url(conn: Conn, chat_id: int, rotate: bool = False) -> str:
    token = repo.new_dashboard_token(conn, chat_id) if rotate else repo.dashboard_token(conn, chat_id)
    base = config.PUBLIC_URL or f"http://localhost:{config.PORT}"
    return f"{base}/u/{token}"


def dashboard_data(conn: Conn, chat_id: int) -> dict:
    """Everything the dashboard page shows, as plain Python values."""
    from app.db.curriculum import CURRICULUM

    learner = repo.get_learner(conn, chat_id)
    s = repo.stats(conn, chat_id)
    current = learner["current_day"]
    weak = {r["topic"] for r in repo.weak_topics(conn, chat_id, limit=28)}

    plan = []
    for day, topic, focus, difficulty in CURRICULUM:
        state = "done" if day < current else "current" if day == current else "upcoming"
        plan.append({"day": day, "topic": topic, "focus": focus, "difficulty": difficulty,
                     "state": state, "weak": topic in weak})

    scores = [dict(r) for r in repo.topic_scores(conn, chat_id)]
    most = max((r["attempts"] for r in scores), default=0)
    for r in scores:
        for key in ("attempts", "solved", "partial", "failed"):
            r[key] = int(r[key])
        r["avg_hints"] = float(r["avg_hints"] or 0)
        r["weak"] = r["topic"] in weak
        r["width"] = 100 * r["attempts"] / most if most else 0  # bar length vs the busiest topic

    attempts = int(s["attempts"])
    return {
        "name": learner["name"] or "Learner",
        "day": current,
        "total_days": TOTAL_DAYS,
        "days_done": current - 1,
        "today": plan[current - 1],
        "attempts": attempts,
        "solved": int(s["solved"]),
        "partial": int(s["partial"]),
        "failed": int(s["failed"]),
        "hints": int(s["hints"]),
        "solve_rate": round(100 * int(s["solved"]) / attempts) if attempts else None,
        "lesson_time": learner["lesson_time"],
        "timezone": learner["timezone"],
        "plan": plan,
        "scores": scores,
        "weak": sorted(weak),
        "recent": [dict(r) for r in repo.recent_attempts(conn, chat_id, limit=12)],
    }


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
