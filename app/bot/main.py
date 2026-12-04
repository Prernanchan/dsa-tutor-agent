"""The Telegram bot: commands plus the tutor agent for every other message.

Run from the project root:  python -m app.bot.main
Stop with Ctrl+C.
"""

import asyncio
import logging

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from app.config import require
from app.db import repo
from app.db.curriculum import TOTAL_DAYS, seed_curriculum
from app.db.database import connect, init_db
from app.services import split_message, todays_lesson, tutor_reply

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
# httpx logs every polling request; keep the output readable.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bot")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the /start command (Telegram sends it when you first open a bot)."""
    name = update.effective_user.first_name
    with connect() as conn:
        learner = repo.get_or_create_learner(conn, update.effective_chat.id, name)
    await update.message.reply_text(
        f"Hi {name}! I'm your DSA tutor. You're on day {learner['current_day']} "
        f"of {TOTAL_DAYS}. Send /today for today's topic, or /lesson for the full lesson."
    )


async def today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles /today: shows this learner's topic for the current day."""
    chat_id = update.effective_chat.id
    with connect() as conn:
        repo.get_or_create_learner(conn, chat_id, update.effective_user.first_name)
        row = repo.get_today(conn, chat_id)
    await update.message.reply_text(
        f"Day {row['day']}/{TOTAL_DAYS}: {row['topic']} ({row['difficulty']})\n"
        f"Focus: {row['focus']}"
    )


def _load_lesson(chat_id: int, name: str) -> tuple:
    """Blocking work (DB + LLM call), run in a thread so the bot stays responsive."""
    with connect() as conn:
        repo.get_or_create_learner(conn, chat_id, name)
        return todays_lesson(conn, chat_id)


async def lesson(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles /lesson: sends today's lesson (generated once, then reused)."""
    await update.message.reply_text("Preparing today's lesson...")
    try:
        day_row, text = await asyncio.to_thread(
            _load_lesson, update.effective_chat.id, update.effective_user.first_name
        )
    except Exception:
        log.exception("lesson generation failed")
        await update.message.reply_text("Sorry, I couldn't make the lesson. Try /lesson again in a minute.")
        return

    header = f"Day {day_row['day']}/{TOTAL_DAYS}: {day_row['topic']}\n\n"
    for part in split_message(header + text):
        await update.message.reply_text(part)


def _tutor(chat_id: int, name: str, text: str) -> str:
    """Blocking work (DB + LLM call), run in a thread so the bot stays responsive."""
    with connect() as conn:
        repo.get_or_create_learner(conn, chat_id, name)
        return tutor_reply(conn, chat_id, text)


async def talk(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles every normal text message: hints, code review, quiz answers, questions."""
    await update.effective_chat.send_action(ChatAction.TYPING)
    try:
        reply = await asyncio.to_thread(
            _tutor, update.effective_chat.id, update.effective_user.first_name, update.message.text
        )
    except Exception:
        log.exception("tutor reply failed")
        await update.message.reply_text("Sorry, something went wrong on my side. Please try again in a minute.")
        return
    for part in split_message(reply):
        await update.message.reply_text(part)


def main() -> None:
    # Make sure tables and the 28-day plan exist before the first message.
    with connect() as conn:
        init_db(conn)
        seed_curriculum(conn)

    app = Application.builder().token(require("TELEGRAM_BOT_TOKEN")).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("today", today))
    app.add_handler(CommandHandler("lesson", lesson))
    # TEXT & ~COMMAND = plain text, but not things starting with "/".
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, talk))

    log.info("Bot is running. Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()
