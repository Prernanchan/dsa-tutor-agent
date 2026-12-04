"""The Telegram bot: commands plus the tutor agent for every other message.

Run from the project root:  python -m app.bot.main
Stop with Ctrl+C.
"""

import asyncio
import logging
from collections.abc import Callable

from telegram import BotCommand, Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from app import services
from app.config import require
from app.db import repo
from app.db.curriculum import TOTAL_DAYS, seed_curriculum
from app.db.database import init_db, session

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
)
# httpx logs every polling request; keep the output readable.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bot")

COMMANDS = [
    ("lesson", "Today's lesson"),
    ("today", "Today's topic"),
    ("hint", "A hint for the problem you're on (/hint 2 for problem 2)"),
    ("problem", "Switch problem: /problem 2"),
    ("quiz", "A quick question on today's topic"),
    ("done", "Finish today and move to the next day"),
    ("progress", "Your progress so far"),
    ("weak", "Topics to revisit"),
    ("help", "How to use the tutor"),
]

HELP = f"""How it works

1. /lesson gives you today's topic: the idea, a diagram, a Python template and 3 practice problems.
2. Work on a problem. Stuck? Send "hint" (or /hint 2). Each hint is a bit more direct.
3. Paste your code and I'll review it: solved, almost, or not yet, with feedback.
4. /quiz checks your understanding. Just reply with your answer.
5. Ask me anything about DSA in plain words.
6. /done when you're finished, to move on to tomorrow's topic.

/progress shows how you're doing, /weak the topics to revisit.
The plan has {TOTAL_DAYS} days: graphs first, then core DSA."""


# ---- plumbing: run DB/LLM work off the event loop, reply in parts ----

def _blocking(chat_id: int, name: str, fn: Callable, args: tuple):
    with session() as conn:
        repo.get_or_create_learner(conn, chat_id, name)
        return fn(conn, chat_id, *args)


async def run(update: Update, fn: Callable, *args, typing: bool = True, failure: str | None = None):
    """Call fn(conn, chat_id, *args) in a thread. On error, tell the user and return None."""
    if typing:
        await update.effective_chat.send_action(ChatAction.TYPING)
    try:
        return await asyncio.to_thread(
            _blocking, update.effective_chat.id, update.effective_user.first_name, fn, args
        )
    except Exception:
        log.exception("%s failed", getattr(fn, "__name__", fn))
        await update.message.reply_text(failure or "Sorry, something went wrong on my side. Please try again in a minute.")
        return None


async def send(update: Update, text: str) -> None:
    for part in services.split_message(text):
        await update.message.reply_text(part)


# ---- commands ----

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    name = update.effective_user.first_name
    learner = await run(update, lambda conn, chat_id: repo.get_today(conn, chat_id), typing=False)
    if learner is None:
        return
    await send(update, f"Hi {name}! 👋 I'm your DSA tutor.\n\nYou're on day {learner['day']} of {TOTAL_DAYS}: "
                       f"{learner['topic']}.\n\n{HELP}")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await send(update, HELP)


async def today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    row = await run(update, lambda conn, chat_id: repo.get_today(conn, chat_id), typing=False)
    if row:
        await send(update, f"Day {row['day']}/{TOTAL_DAYS}: {row['topic']} ({row['difficulty']})\n"
                           f"Focus: {row['focus']}\n\nSend /lesson for the full lesson.")


async def lesson(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("Preparing today's lesson...")
    result = await run(update, services.todays_lesson,
                       failure="Sorry, I couldn't make the lesson. Try /lesson again in a minute.")
    if result:
        day_row, text = result
        await send(update, f"Day {day_row['day']}/{TOTAL_DAYS}: {day_row['topic']}\n\n{text}")


async def hint(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    number = context.args[0] if context.args else ""
    ask = f"hint for problem {number}" if number in ("1", "2", "3") else "hint"
    reply = await run(update, services.tutor_reply, ask)
    if reply:
        await send(update, reply)


async def problem(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    number = context.args[0] if context.args else ""
    if number not in ("1", "2", "3"):
        await update.message.reply_text("Which one? Send /problem 1, /problem 2 or /problem 3.")
        return
    def switch(conn, chat_id, n):
        repo.set_active_problem(conn, chat_id, n)
        return True

    if await run(update, switch, int(number), typing=False):
        await update.message.reply_text(
            f"Working on problem {number}. Paste your code when ready, or send /hint if you're stuck."
        )


async def quiz(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    question = await run(update, services.start_quiz)
    if question:
        await send(update, f"🧠 Quiz\n\n{question}\n\nReply with your answer.")


async def done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    result = await run(update, services.finish_day, typing=False)
    if result is None:
        return
    finished, row = result
    if finished:
        await send(update, f"🎉 You've finished all {TOTAL_DAYS} days! You can keep practising "
                           "here, or use /quiz and /weak to review.")
    else:
        await send(update, f"Nice work! ✅ On to day {row['day']}/{TOTAL_DAYS}: {row['topic']}.\n"
                           "Send /lesson when you're ready.")


async def progress(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = await run(update, services.progress_text, typing=False)
    if text:
        await send(update, text)


async def weak(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = await run(update, services.weak_text, typing=False)
    if text:
        await send(update, text)


async def talk(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Every normal text message: hints, code review, quiz answers, questions."""
    reply = await run(update, services.tutor_reply, update.message.text)
    if reply:
        await send(update, reply)


async def post_init(app: Application) -> None:
    """Show the commands in Telegram's menu button."""
    await app.bot.set_my_commands([BotCommand(name, desc) for name, desc in COMMANDS])


def main() -> None:
    # Make sure tables and the 28-day plan exist before the first message.
    with session() as conn:
        init_db(conn)
        seed_curriculum(conn)

    app = Application.builder().token(require("TELEGRAM_BOT_TOKEN")).post_init(post_init).build()

    handlers = {
        "start": start, "help": help_cmd, "today": today, "lesson": lesson, "hint": hint,
        "problem": problem, "quiz": quiz, "done": done, "progress": progress, "weak": weak,
    }
    for name, handler in handlers.items():
        app.add_handler(CommandHandler(name, handler))
    # TEXT & ~COMMAND = plain text, but not things starting with "/".
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, talk))

    log.info("Bot is running. Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()
