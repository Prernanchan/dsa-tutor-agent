"""The web app: landing page, private dashboards, and the Telegram bot.

One process runs everything, which is what a free host needs:
    uvicorn app.web.server:app --port 8000
or simply:  python -m app.web.server

With PUBLIC_URL set (hosted), Telegram pushes updates to /telegram/<secret>.
Without it (on your laptop), the bot polls Telegram instead.
"""

import asyncio
import hmac
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from telegram import Update

from app import config, services
from app.bot.main import build_application, nightly_loop, prepare_database, set_commands
from app.db import repo
from app.db.curriculum import CURRICULUM, TOTAL_DAYS
from app.db.database import session

log = logging.getLogger("web")
HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")

# Pages that show personal data must not be cached or indexed, or leak the link.
PRIVATE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
}


def webhook_path() -> str:
    return f"/telegram/{config.WEBHOOK_SECRET}"


@asynccontextmanager
async def lifespan(web: FastAPI):
    await asyncio.to_thread(prepare_database)
    bot_app = build_application()
    await bot_app.initialize()
    await set_commands(bot_app)
    await bot_app.start()  # starts processing the update queue

    if config.PUBLIC_URL:
        if not config.WEBHOOK_SECRET:
            raise RuntimeError("WEBHOOK_SECRET is missing; add it next to PUBLIC_URL")
        await bot_app.bot.set_webhook(
            config.PUBLIC_URL + webhook_path(),
            secret_token=config.WEBHOOK_SECRET,
            allowed_updates=Update.ALL_TYPES,
        )
        log.info("Webhook set; receiving updates at %s/telegram/...", config.PUBLIC_URL)
    else:
        await bot_app.bot.delete_webhook()
        await bot_app.updater.start_polling()
        log.info("Local mode: polling Telegram. Dashboard at http://localhost:%s", config.PORT)

    nightly = asyncio.create_task(nightly_loop(bot_app))
    web.state.bot_app = bot_app
    web.state.bot_username = bot_app.bot.username
    try:
        yield
    finally:
        nightly.cancel()
        if bot_app.updater and bot_app.updater.running:
            await bot_app.updater.stop()
        await bot_app.stop()
        await bot_app.shutdown()


app = FastAPI(title="DSA Tutor", lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


@app.get("/health")
async def health() -> dict:
    """For uptime pings (they also keep a free server awake)."""
    return {"ok": True}


@app.post("/telegram/{secret}")
async def telegram_webhook(secret: str, request: Request) -> JSONResponse:
    header = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    expected = config.WEBHOOK_SECRET
    if not expected or not (hmac.compare_digest(secret, expected) and hmac.compare_digest(header, expected)):
        raise HTTPException(status_code=403)
    bot_app = request.app.state.bot_app
    update = Update.de_json(await request.json(), bot_app.bot)
    await bot_app.update_queue.put(update)  # answered in the background; reply to Telegram now
    return JSONResponse({"ok": True})


def _bot_name(request: Request) -> str:
    """The bot's @username (known once the bot has started)."""
    return getattr(request.app.state, "bot_username", None) or "Prerna_dsa_tutor_bot"


def _learner_count() -> int:
    with session() as conn:
        return conn.execute("SELECT COUNT(*) AS n FROM progress").fetchone()["n"]


@app.get("/", response_class=HTMLResponse)
async def landing(request: Request):
    learners = await asyncio.to_thread(_learner_count)
    return templates.TemplateResponse(
        request,
        "landing.html",
        {
            "bot": _bot_name(request),
            "plan": CURRICULUM,
            "total_days": TOTAL_DAYS,
            "learners": learners,
            "daily_limit": config.DAILY_AI_LIMIT_PER_USER,
        },
    )


def _dashboard(token: str) -> dict | None:
    with session() as conn:
        learner = repo.learner_by_token(conn, token)
        return services.dashboard_data(conn, learner["chat_id"]) if learner else None


@app.get("/u/{token}", response_class=HTMLResponse)
async def dashboard(token: str, request: Request):
    data = await asyncio.to_thread(_dashboard, token)
    if data is None:
        return templates.TemplateResponse(
            request, "not_found.html", {"bot": _bot_name(request)},
            status_code=404, headers=PRIVATE_HEADERS,
        )
    return templates.TemplateResponse(
        request, "dashboard.html", {"d": data, "bot": _bot_name(request)},
        headers=PRIVATE_HEADERS,
    )


def main() -> None:
    import uvicorn

    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
    uvicorn.run("app.web.server:app", host="0.0.0.0", port=config.PORT)


if __name__ == "__main__":
    main()
