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

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
# httpx logs every polling request; keep the output readable.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bot")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the /start command (Telegram sends it when you first open a bot)."""
    name = update.effective_user.first_name
    await update.message.reply_text(
        f"Hi {name}! I'm your DSA tutor. For now I just echo what you send."
    )


async def echo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles every normal text message: replies with the same text.

    Later this is where your reply gets routed to the tutor agent.
    """
    text = update.message.text
    log.info("chat %s said: %s", update.effective_chat.id, text)
    await update.message.reply_text(f"You said: {text}")


def main() -> None:
    app = Application.builder().token(require("TELEGRAM_BOT_TOKEN")).build()

    app.add_handler(CommandHandler("start", start))
    # TEXT & ~COMMAND = plain text, but not things starting with "/".
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, echo))

    log.info("Bot is running. Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()
