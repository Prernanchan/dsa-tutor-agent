"""One shared Groq client and a tiny helper to ask it something."""

from functools import lru_cache

from groq import Groq

from app.config import GROQ_MODEL, require


@lru_cache(maxsize=1)
def get_client() -> Groq:
    """Created once, on first use (so importing this file needs no API key)."""
    return Groq(api_key=require("GROQ_API_KEY"))


def chat(system: str, user: str, max_tokens: int = 4000, temperature: float = 0.4) -> str:
    """Send one system + user message and return the model's text reply."""
    response = get_client().chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=max_tokens,
        temperature=temperature,
    )
    text = (response.choices[0].message.content or "").strip()
    if not text:
        raise RuntimeError("The model returned an empty reply; try again.")
    return text
