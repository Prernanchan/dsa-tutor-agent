"""The Telegram bot: commands plus the tutor agent for every other message.

build_application() is shared: the web server (app/web/server.py) runs it
with a webhook when hosted, or with polling locally. To run only the bot,
without the dashboard:  python -m app.bot.main   (Ctrl+C to stop)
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

from telegram.error import Forbidden

from app import config, services
from app.config import require
from app.db import repo
from app.db.curriculum import TOTAL_DAYS, seed_curriculum
from app.db.database import init_db, session
from app.quota import QuotaExceeded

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
    ("dashboard", "Your private progress dashboard"),
    ("settime", "Nightly lesson time: /settime 21:00"),
    ("privacy", "What I store about you"),
    ("reset", "Delete your data and start over"),
    ("help", "How to use the tutor"),
]

HELP = f"""How it works

1. /lesson gives you today's topic: the idea, a diagram, a Python template and 3 practice problems.
2. Work on a problem. Stuck? Send "hint" (or /hint 2). Each hint is a bit more direct.
3. Paste your code and I'll review it: solved, almost, or not yet, with feedback.
4. /quiz checks your understanding. Just reply with your answer.
5. Ask me anything about DSA in plain words.
6. /done when you're finished, to move on to tomorrow's topic.

/progress shows how you're doing, /weak the topics to revisit, and /dashboard opens your private progress page.
/settime 21:00 sends you the lesson every night. /privacy explains what I store.

The plan has {TOTAL_DAYS} days: graphs first, then core DSA. Each person gets {config.DAILY_AI_LIMIT_PER_USER} tutor replies a day."""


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
    except QuotaExceeded as limit:
        await update.message.reply_text(str(limit))
        return None
    except Exception as error:
        if type(error).__name__ in ("RateLimitError", "APITimeoutError", "APIConnectionError", "InternalServerError"):
            log.warning("Groq unavailable: %s", error)
            await update.message.reply_text("The AI is busy right now. 🙏 Please try again in a minute.")
            return None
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


async def dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    url = await run(update, services.dashboard_url, typing=False)
    if url:
        await send(update, f"📊 Your private dashboard:\n{url}\n\nAnyone with this link can see your progress, "
                           "so keep it to yourself. /newlink makes a fresh one.")


async def newlink(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    url = await run(update, services.dashboard_url, True, typing=False)
    if url:
        await send(update, f"🔑 New dashboard link (the old one no longer works):\n{url}")


async def settime(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    def apply(conn, chat_id, args):
        try:
            return services.set_lesson_time(conn, chat_id, args)
        except ValueError as problem:
            return str(problem)

    reply = await run(update, apply, list(context.args), typing=False)
    if reply:
        await send(update, reply)


async def privacy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await send(update, services.PRIVACY)


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if [a.lower() for a in context.args] != ["yes"]:
        await update.message.reply_text(
            "⚠️ This deletes your progress, attempts, lessons and chat history for good.\n"
            "If you're sure, send: /reset yes"
        )
        return

    # Not via run(): it would create the learner again just before deleting.
    try:
        await asyncio.to_thread(_wipe, update.effective_chat.id)
    except Exception:
        log.exception("reset failed")
        await update.message.reply_text("Sorry, I couldn't reset just now. Please try again.")
        return
    await update.message.reply_text("🧹 Done. Everything about you is deleted. Send /start to begin again.")


def _wipe(chat_id: int) -> None:
    with session() as conn:
        repo.delete_learner(conn, chat_id)


async def talk(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Every normal text message: hints, code review, quiz answers, questions."""
    reply = await run(update, services.tutor_reply, update.message.text)
    if reply:
        await send(update, reply)


# ---- nightly lessons (phase 7) ----

async def nightly_loop(app: Application) -> None:
    """Once a minute: send the nightly lesson to everyone whose time has come.

    Runs inside the bot process (no Airflow). Due-ness is stored in the
    database, so a restart or a sleeping server never sends a lesson twice,
    and a missed minute is caught up later the same evening.
    """
    while True:
        try:
            due = await asyncio.to_thread(_due_now)
            for chat_id in due:
                await _send_nightly(app, chat_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("nightly loop failed; retrying next minute")
        await asyncio.sleep(60)


def _due_now() -> list[int]:
    with session() as conn:
        return services.due_for_nightly(conn)


def _nightly_text(chat_id: int) -> str | None:
    with session() as conn:
        return services.nightly_lesson(conn, chat_id)


def _turn_off(chat_id: int) -> None:
    with session() as conn:
        repo.set_lesson_time(conn, chat_id, None)


async def _send_nightly(app: Application, chat_id: int) -> None:
    try:
        text = await asyncio.to_thread(_nightly_text, chat_id)
        if text:
            for part in services.split_message(text):
                await app.bot.send_message(chat_id, part)
            log.info("nightly lesson sent to %s", chat_id)
    except Forbidden:
        log.info("chat %s blocked the bot; turning nightly lessons off", chat_id)
        await asyncio.to_thread(_turn_off, chat_id)
    except QuotaExceeded:
        log.warning("daily total reached; nightly lesson for %s skipped", chat_id)
    except Exception:
        log.exception("nightly lesson for %s failed", chat_id)


# ---- wiring ----

def prepare_database() -> None:
    """Make sure tables and the 28-day plan exist before the first message."""
    with session() as conn:
        init_db(conn)
        seed_curriculum(conn)


def build_application(**builder_options) -> Application:
    """The bot with every handler attached (not started yet)."""
    builder = Application.builder().token(require("TELEGRAM_BOT_TOKEN"))
    # Handle many people at once: one slow AI reply must not hold up everyone else.
    builder = builder.concurrent_updates(True)
    for name, value in builder_options.items():
        builder = getattr(builder, name)(value)
    app = builder.build()

    handlers = {
        "start": start, "help": help_cmd, "today": today, "lesson": lesson, "hint": hint,
        "problem": problem, "quiz": quiz, "done": done, "progress": progress, "weak": weak,
        "dashboard": dashboard, "newlink": newlink, "settime": settime, "privacy": privacy,
        "reset": reset,
    }
    for name, handler in handlers.items():
        app.add_handler(CommandHandler(name, handler))
    # TEXT & ~COMMAND = plain text, but not things starting with "/".
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, talk))
    return app


async def set_commands(app: Application) -> None:
    """Show the commands in Telegram's menu button."""
    await app.bot.set_my_commands([BotCommand(name, desc) for name, desc in COMMANDS])


async def _post_init(app: Application) -> None:
    await set_commands(app)
    app.create_task(nightly_loop(app))


def main() -> None:
    """Bot only, polling (handy for local testing without the web server)."""
    prepare_database()
    app = build_application(post_init=_post_init)
    log.info("Bot is running. Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()
