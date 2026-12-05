# DSA Tutor Agent

A free DSA tutor that lives in Telegram. It sends a short lesson every day, gives hints that
nudge instead of spoil, reviews your code, quizzes you, tracks the topics you struggle with,
and gives you a private progress dashboard.

**Try it:** open [@Prerna_dsa_tutor_bot](https://t.me/Prerna_dsa_tutor_bot) on Telegram and press Start.

## What it does

| | |
|---|---|
| 📚 **Daily lesson** | `/lesson`: the idea, an ASCII diagram, a Python template and 3 practice problems |
| 💡 **Hints** | Send `hint` (or `/hint 2`). Each hint is more direct; none gives the answer |
| 🧪 **Code review** | Paste your code: a verdict (solved / almost / not yet), complexity and one improvement |
| 🧠 **Quiz** | `/quiz` asks one question on today's topic and grades your reply |
| 🎯 **Weak topics** | Every attempt is scored; weak topics come back in later lessons (`/weak`) |
| 🌙 **Nightly lesson** | `/settime 21:00` sends the next lesson every evening, in your timezone |
| 📊 **Dashboard** | `/dashboard` gives you a private link to your progress page |

The 28-day plan covers graphs first (BFS, DFS, Union-Find, topological sort, Dijkstra), then
core DSA (two pointers, sliding window, binary search, trees, heaps, DP, tries).

All commands: `/lesson` `/today` `/hint` `/problem` `/quiz` `/done` `/progress` `/weak`
`/dashboard` `/newlink` `/settime` `/privacy` `/reset` `/help`.

## How it works

```
Telegram ──► FastAPI (webhook) ──► python-telegram-bot handlers
                                        │
                     ┌──────────────────┼───────────────────┐
                     ▼                  ▼                   ▼
             commands (/lesson,   LangGraph tutor      nightly loop
             /quiz, /done ...)    route → hint |       (every minute:
                                  review | quiz |      who is due?)
                                  answer
                     └──────────────────┼───────────────────┘
                                        ▼
                      Groq LLM (quota-checked)   Postgres / SQLite
```

- **Tutor agent** ([app/agent/graph.py](app/agent/graph.py)): a LangGraph graph. A rule-based
  router ([app/agent/router.py](app/agent/router.py)) decides whether a message is code, a hint
  request, a quiz answer or a question, so each message costs exactly one LLM call.
- **Fair use** ([app/quota.py](app/quota.py)): every AI call is counted. Each person gets 30
  replies a day and everyone together 1,000, so one heavy user can't drain the shared Groq quota.
- **Nightly lessons** run inside the app, no extra scheduler. Who is due is stored in the
  database, so a restart never sends a lesson twice and a missed minute is caught up.
- **Database** ([app/db/](app/db/)): plain SQL that runs on both SQLite (local, tests) and
  PostgreSQL (hosted). The tests run against both.
- **Dashboard** ([app/web/](app/web/)): server-rendered pages, no JavaScript framework. Each
  learner gets an unguessable link; `/newlink` replaces it.

## Run it locally

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env              # then add your Telegram bot token and Groq API key
python -m app.web.server          # bot + dashboard on http://localhost:8000
```

Locally the bot polls Telegram and the data goes to `data/tutor.db` (SQLite). Run the tests
with `python -m pytest`. To run them on Postgres too, set `TEST_DATABASE_URL` to a throwaway
database.

## Deploy (free): Render + Supabase

1. **Database.** Create a free project at [supabase.com](https://supabase.com). Open
   **Connect**, choose **Session pooler**, and copy the URI (put your database password in it).
2. **App.** At [render.com](https://render.com): **New → Blueprint**, pick this repository.
   Render reads [render.yaml](render.yaml) and asks for:
   `TELEGRAM_BOT_TOKEN`, `GROQ_API_KEY`, `DATABASE_URL` (the Supabase URI) and
   `TELEGRAM_CHAT_ID` (your own chat, which gets no daily limit).
3. **Keep it awake.** Render's free plan sleeps after 15 idle minutes. In this repo's
   **Settings → Secrets and variables → Actions → Variables**, add `APP_URL` with your Render
   address. [keepalive.yml](.github/workflows/keepalive.yml) then pings it every 10 minutes.

On startup the app creates its tables and points Telegram's webhook at itself, so there is
nothing else to configure.

## Privacy

The bot stores each learner's Telegram first name and chat ID, progress, attempts, lessons and
last few messages. Messages are sent to Groq to generate replies. `/privacy` explains this in
the bot and `/reset` deletes everything about a learner.
