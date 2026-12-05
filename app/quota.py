"""Phase 8: share one Groq quota fairly between everyone using the bot.

Call charge() right before each AI call. It counts the call, or raises
QuotaExceeded with a message that can be shown to the learner as-is.
"""

from datetime import datetime, timezone

from app import config
from app.db import repo
from app.db.database import Conn


class QuotaExceeded(Exception):
    """Raised instead of making an AI call; str(error) is a friendly message."""


def today_utc() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def charge(conn: Conn, chat_id: int, per_user: bool = True) -> None:
    """Count one AI call for this learner, or raise if a daily limit is reached.

    per_user=False is for calls the learner didn't ask for (the nightly
    lesson): they only count toward the everyone-total.
    """
    day = today_utc()
    if repo.calls_today(conn, 0, day) >= config.DAILY_AI_LIMIT_TOTAL:
        raise QuotaExceeded(
            "The tutor has reached its daily limit for everyone, so it's resting until "
            "midnight UTC. 😴 Your progress is saved. /progress and /help still work."
        )
    if (
        per_user
        and chat_id not in config.ADMIN_CHAT_IDS
        and repo.calls_today(conn, chat_id, day) >= config.DAILY_AI_LIMIT_PER_USER
    ):
        raise QuotaExceeded(
            f"You've used today's {config.DAILY_AI_LIMIT_PER_USER} tutor replies. 🙌 "
            "Great effort! They reset at midnight UTC. Meanwhile, /progress and /weak still work."
        )
    repo.count_call(conn, chat_id, day)
