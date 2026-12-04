"""Phase 2: a minimal Telegram bot that echoes your messages.

Run from the project root:  python -m app.bot.main
Stop with Ctrl+C.
"""

import logging

from telegram import Update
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
        f"of {TOTAL_DAYS}. Send /today to see today's topic."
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


async def echo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles every normal text message: replies with the same text.

    Later this is where your reply gets routed to the tutor agent.
    """
    text = update.message.text
    log.info("chat %s said: %s", update.effective_chat.id, text)
    await update.message.reply_text(f"You said: {text}")


def main() -> None:
    # Make sure tables and the 28-day plan exist before the first message.
    with connect() as conn:
        init_db(conn)
        seed_curriculum(conn)

    app = Application.builder().token(require("TELEGRAM_BOT_TOKEN")).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("today", today))
    # TEXT & ~COMMAND = plain text, but not things starting with "/".
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, echo))

    log.info("Bot is running. Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()
