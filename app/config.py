"""The single place that reads settings from .env.

Every other file imports from here instead of calling os.getenv itself,
so if a key is renamed it changes in one place.
"""

import hashlib
import os

from dotenv import load_dotenv

# Reads .env (if present) into the process environment.
load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
# Your own chat with the bot; the nightly lesson is sent here.
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
# Groq retires models over time; change this in .env without touching code.
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///data/tutor.db")

# Public address of the web app, e.g. https://dsa-tutor.onrender.com.
# When set, Telegram sends updates to it (webhook) instead of the bot polling,
# and /dashboard links use it. Empty = local mode (polling, localhost links).
# On Render, RENDER_EXTERNAL_URL is set automatically, so PUBLIC_URL can stay empty.
PUBLIC_URL = (os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").rstrip("/")
# Secret part of the webhook path, so only Telegram can post updates. Any
# string works: it's hashed to hex, so it only uses characters Telegram accepts.
_RAW_WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
WEBHOOK_SECRET = hashlib.sha256(_RAW_WEBHOOK_SECRET.encode()).hexdigest() if _RAW_WEBHOOK_SECRET else ""
PORT = int(os.getenv("PORT", "8000"))

# Sharing the Groq quota: AI replies per learner per day, and for everyone together.
DAILY_AI_LIMIT_PER_USER = int(os.getenv("DAILY_AI_LIMIT_PER_USER", "30"))
DAILY_AI_LIMIT_TOTAL = int(os.getenv("DAILY_AI_LIMIT_TOTAL", "1000"))
# Chats with no per-user limit (comma-separated). Your own chat is always included.
ADMIN_CHAT_IDS = {
    int(x) for x in (os.getenv("ADMIN_CHAT_IDS", "") + "," + TELEGRAM_CHAT_ID).split(",") if x.strip()
}


def require(name: str) -> str:
    """Return a setting, or stop with a clear message if it is missing.

    Call this where a key is actually needed (e.g. require("GROQ_API_KEY")
    when creating the Groq client), so the app fails early and clearly.
    """
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is missing; add it to your .env file")
    return value
