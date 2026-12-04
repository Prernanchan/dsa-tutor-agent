"""The single place that reads settings from .env.

Every other file imports from here instead of calling os.getenv itself,
so if a key is renamed it changes in one place.
"""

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


def require(name: str) -> str:
    """Return a setting, or stop with a clear message if it is missing.

    Call this where a key is actually needed (e.g. require("GROQ_API_KEY")
    when creating the Groq client), so the app fails early and clearly.
    """
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is missing; add it to your .env file")
    return value
