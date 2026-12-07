<div align="center">

# 🧑‍🏫 DSA Tutor Agent

### A patient DSA tutor that lives in your Telegram

*One lesson a day. Hints that nudge instead of spoil. Code reviews that tell you the truth.*

<a href="https://t.me/Prerna_dsa_tutor_bot"><img src="https://img.shields.io/badge/Try_it_on_Telegram-0d1117?style=for-the-badge&logo=telegram&logoColor=26A5E4" /></a>
<a href="https://dsa-tutor-qo0a.onrender.com"><img src="https://img.shields.io/badge/Live_site-0d1117?style=for-the-badge&logo=render&logoColor=58A6FF" /></a>

![Python](https://img.shields.io/badge/Python_3.11-3776AB?style=flat-square&logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?style=flat-square&logo=langchain&logoColor=white)
![Groq](https://img.shields.io/badge/Groq-F55036?style=flat-square)
![Telegram](https://img.shields.io/badge/python--telegram--bot-26A5E4?style=flat-square&logo=telegram&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![Render](https://img.shields.io/badge/Render-000000?style=flat-square&logo=render&logoColor=white)
[![Tests](https://github.com/Prernanchan/dsa-tutor-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/Prernanchan/dsa-tutor-agent/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-1f6feb?style=flat-square)](LICENSE)

</div>

---

## 💭 Why I built this

Grinding DSA alone has two failure modes: you get stuck and give up, or you get stuck, open the
solution, and learn nothing. A good tutor sits in between. They give you **just enough** of a nudge,
look at your code honestly, and remember which topics trip you up.

So I built one. It's free, it's open to anyone, and it lives where I already spend my time: Telegram.

## 🎬 What a session looks like

```text
You   ▸ /lesson
Tutor ▸ Day 2 · BFS 🌊
        BFS explores a graph level by level, like ripples in a pond...
            1 ── 2 ── 4
            │    │
            3 ── 5
        Template:  queue = deque([start]); seen = {start} ...
        Practice:  1) Level order  2) Shortest path in a grid  3) Rotting oranges

You   ▸ hint for problem 2
Tutor ▸ Hint 1: what does BFS guarantee about the FIRST time you reach a cell?

You   ▸ def shortest(grid): ...
Tutor ▸ VERDICT: almost 🟡
        Your BFS is right, but you mark cells visited when you POP them,
        so the same cell enters the queue many times. Time: O(R·C) → can blow up.
        One fix to try: mark visited when you PUSH.

You   ▸ /done
Tutor ▸ Day 2 complete ✅  Tomorrow: DFS.
```
<sub>Illustrative example. Real replies are generated per learner.</sub>

## ✨ Features

| | Feature | How |
|---|---|---|
| 📚 | **Daily lesson** | `/lesson`: the idea, an ASCII diagram, a Python template and 3 practice problems |
| 💡 | **Graded hints** | send `hint` or `/hint 2`. Each level is more direct, and none hands you the answer |
| 🧪 | **Honest code review** | paste code to get a verdict (solved / almost / not yet), the complexity and one improvement |
| 🧠 | **Quiz** | `/quiz` asks one question on today's topic and grades your reply |
| 🎯 | **Weak-topic memory** | every attempt is scored, `/weak` shows where you struggle, and later lessons revisit it |
| 🌙 | **Nightly lessons** | `/settime 21:00` delivers the next lesson every evening, in your timezone |
| 📊 | **Private dashboard** | `/dashboard` gives you an unguessable link to your progress page |
| 🛡️ | **Fair use** | 30 AI replies per person per day, so one heavy user can't drain the shared quota |
| 🗑️ | **Your data, your call** | `/privacy` explains what's stored and `/reset yes` deletes all of it |

## 🗺️ The 28-day plan

```text
Week 1-2  🕸️  GRAPHS      basics → BFS → DFS → grids → shortest path → cycles
                         → Union-Find → topological sort → Dijkstra → review
Week 2-4  🧱  CORE DSA    hashing → two pointers → sliding window → prefix sums
                         → binary search → stacks → linked lists → backtracking
                         → trees → BSTs → heaps → greedy → DP 1D/2D → tries
Day 28    🏁  FINAL       mixed interview-style problems
```

---

## 🏗️ Architecture

The whole system runs in **one Python process** on a free Render instance. The Telegram bot, the AI
tutor, the nightly scheduler and the dashboard all live together. No queue, no worker and no cron
server, so it costs nothing to run.

```mermaid
flowchart LR
    U(["👩‍💻 Learner<br/>on Telegram"]) -->|message| TG["Telegram<br/>servers"]
    TG -->|"webhook<br/>(secret-checked)"| API

    subgraph RENDER["☁️ Render: one free web service"]
        API["FastAPI"] --> PTB["python-telegram-bot<br/>handlers"]
        PTB -->|"/lesson /quiz /done ..."| SVC["services.py<br/>(commands)"]
        PTB -->|"free text / code"| AGENT["🧠 LangGraph<br/>tutor agent"]
        LOOP["🌙 nightly loop<br/>(every 60s)"] --> SVC
        API --> WEB["📊 dashboard<br/>(Jinja2 pages)"]
        SVC --> Q{"🛡️ quota<br/>check"}
        AGENT --> Q
    end

    Q -->|allowed| LLM["⚡ Groq<br/>gpt-oss-120b"]
    SVC & AGENT & WEB & LOOP --> DB[("🐘 Supabase<br/>PostgreSQL")]
    GH["⏰ GitHub Actions<br/>keep-alive ping"] -.->|"/health every 10 min"| API
    U -.->|private link| WEB
```

### 🧠 The tutor agent

Every free-text message goes through a small **LangGraph** state graph. The key design choice is
that **routing uses rules, not the LLM**. Regexes decide whether you pasted code, asked for a hint,
are answering a quiz or are asking a question. So every message costs **exactly one** model call,
which matters when many people share one free API key.

```mermaid
flowchart TD
    START(("message")) --> R{"rule-based router"}
    R -->|"looks like code"| REV["🧪 review<br/>verdict + complexity<br/>records an attempt"]
    R -->|"quiz is open"| QZ["🧠 quiz<br/>grade the answer"]
    R -->|"hint / stuck / clue"| H["💡 hint<br/>next level, never the answer"]
    R -->|"anything else"| A["💬 answer<br/>explain the concept"]
    REV & QZ & H & A --> END(("reply"))
```

Priority order: **code > quiz > hint > question**. A pasted solution is never mistaken for a quiz
answer.

Each node builds a prompt from today's topic, your recent messages and your session state (which
problem you're on and how many hints you've used). The prompts are strict: hint levels 1–2 can't
name the algorithm, and a "not yet" review never includes corrected code.

### 🔁 Life of a message

```mermaid
sequenceDiagram
    autonumber
    participant L as 👩‍💻 Learner
    participant T as Telegram
    participant S as FastAPI + bot
    participant G as Tutor graph
    participant Q as Quota
    participant AI as Groq
    participant D as Postgres

    L->>T: "def bfs(graph): ..."
    T->>S: POST /telegram/{secret}
    S->>S: check secret header ✓
    S->>G: route(text) → review
    G->>D: today's topic, session, recent chat
    G->>Q: charge(chat_id)
    Q->>D: calls today < 30? ✓ +1
    G->>AI: review prompt
    AI-->>G: VERDICT: almost ...
    G->>D: save attempt + messages
    G-->>S: reply (markdown stripped)
    S-->>T: sendMessage
    T-->>L: 🟡 almost: here's why
```

### 🌙 Nightly lessons, without a scheduler

There's no Airflow and no cron. A tiny asyncio loop inside the app wakes up every minute and asks
the database *"who is due?"*

```mermaid
flowchart LR
    T["⏱️ every 60s"] --> W{"for each learner<br/>with /settime"}
    W -->|"local time ≥ lesson_time<br/>and not sent today"| M["mark sent today<br/>(before sending)"]
    M --> N["advance day,<br/>generate next lesson"]
    N --> S["📨 send"]
    W -->|"otherwise"| X["skip"]
```

The "sent today" marker lives in the database, which makes the loop **idempotent**:
- a restart or redeploy never sends a lesson twice
- if the server was asleep at 21:00, the lesson goes out the moment it wakes
- if a learner blocks the bot, their nightly lessons switch off

### 🛡️ Fair use

All learners share one Groq key, so every AI call passes through `quota.charge()` first:

| Limit | Default | Stored as |
|---|---|---|
| Per learner, per day | 30 replies | a `usage` row per `(chat_id, day)` |
| Everyone together, per day | 1,000 replies | a `usage` row with `chat_id = 0` |
| Owner / admins | no personal limit | `TELEGRAM_CHAT_ID`, `ADMIN_CHAT_IDS` |

When a limit is reached, the learner gets a friendly message instead of an error, and the count
resets at midnight UTC.

### 🗃️ Data model

```mermaid
erDiagram
    curriculum ||--o{ progress : "current day"
    progress ||--o{ attempts : makes
    progress ||--o{ lessons : receives
    progress ||--|| sessions : "is working on"
    progress ||--o{ messages : "recent chat"
    progress ||--o{ usage : "AI calls per day"

    curriculum {
        int day PK
        text topic
        text focus
        text difficulty
    }
    progress {
        bigint chat_id PK
        int current_day
        text lesson_time
        text timezone
        text last_auto_date
        text dashboard_token
    }
    attempts {
        int id PK
        int day
        text problem
        text status
        int hints_used
    }
    lessons {
        int id PK
        int day
        text content
    }
    sessions {
        bigint chat_id PK
        int active_problem
        int hints_used
        text quiz_question
    }
    messages {
        int id PK
        text role
        text content
    }
    usage {
        bigint chat_id PK
        text day PK
        int calls
    }
```

**One SQL codebase, two databases.** The same queries run on **SQLite** (local development and
tests) and **PostgreSQL** (production). A thin `Conn` wrapper translates placeholders, and the SQL
sticks to the portable subset: `CASE` instead of `MIN(a,b)`, `RETURNING id` and `ON CONFLICT`.
CI runs all the tests against both.

Deleting a learner cascades through every table, so `/reset yes` really does remove everything.

### 📊 The dashboard

`/dashboard` gives you a private link like `/u/<random-token>`. There's no login, because the link
itself is the key, and `/newlink` replaces it if it ever leaks. The page is server-rendered
(Jinja2 with about 20 lines of JavaScript for tooltips) and shows:

- KPIs: days completed, solve rate, attempts, hints used, nightly lesson time
- results by topic, as stacked bars with a table view for screen readers
- your weak topics, a 28-day plan grid and recent attempts
- dark and light themes, following your system

Private pages are sent with `no-store`, `noindex` and `no-referrer`, so they're never cached,
indexed or leaked through a referrer.

### 🔐 Security notes

- The Telegram webhook URL has a secret path, and every request must carry Telegram's
  `X-Telegram-Bot-Api-Secret-Token` header. Both are compared in constant time.
- Secrets live only in environment variables, and `.env` is git-ignored.
- Dashboard tokens come from `secrets.token_urlsafe(24)` (192 random bits).

---

## 📁 Project structure

```text
app/
├── agent/          🧠 LangGraph tutor
│   ├── router.py      rule-based routing (no LLM call)
│   ├── graph.py       hint / review / quiz / answer nodes
│   └── prompts.py     the tutor's personality and rules
├── bot/main.py     🤖 Telegram commands, error handling, nightly loop
├── db/             🗃️ schema, portable SQL, 28-day curriculum
├── llm/            ⚡ Groq client + lesson generator
├── web/            📊 FastAPI server, webhook, dashboard templates
├── quota.py        🛡️ fair-use limits
├── services.py     🧩 shared logic used by bot, agent and loop
└── config.py       ⚙️ environment settings
tests/              ✅ 44 tests: offline LLM fakes, SQLite + Postgres
render.yaml         ☁️ one-click Render Blueprint
.github/workflows/  🔁 CI tests + keep-alive ping
```

## 🧰 Tech stack

| Layer | Choice | Why |
|---|---|---|
| Chat interface | **Telegram** + python-telegram-bot 22 | free, on every phone, no app to build |
| Agent | **LangGraph** | explicit, testable state graph instead of a black-box agent loop |
| LLM | **Groq** · `openai/gpt-oss-120b` | very fast inference on a free tier |
| Web | **FastAPI** + Jinja2 | webhook and dashboard in one async server |
| Database | **PostgreSQL** (Supabase) / SQLite | free hosted Postgres, zero-setup local SQLite |
| Hosting | **Render** free tier | Blueprint deploys, kept awake by GitHub Actions |
| CI | **GitHub Actions** | tests on SQLite and on a real Postgres 16 service |

---

## 🚀 Run it yourself

### Locally

```bash
git clone https://github.com/Prernanchan/dsa-tutor-agent.git
cd dsa-tutor-agent
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env              # add a bot token from @BotFather and a Groq API key
python -m app.web.server          # bot + dashboard on http://localhost:8000
```

Locally the bot **polls** Telegram (no public URL needed) and stores data in `data/tutor.db`.

### Tests

```bash
python -m pytest                                        # SQLite
TEST_DATABASE_URL=postgresql://... python -m pytest     # Postgres too
```

The LLM is faked in tests, so they run offline, fast and free.

### Deploy for free (Render + Supabase)

1. **Database:** create a free [Supabase](https://supabase.com) project. Under **Connect →
   Direct → Session pooler**, copy the URI and put your password in it.
2. **App:** on [Render](https://render.com), choose **New → Blueprint** and pick your fork.
   Fill in `TELEGRAM_BOT_TOKEN`, `GROQ_API_KEY`, `DATABASE_URL` and `TELEGRAM_CHAT_ID`.
3. **Keep it awake:** in GitHub **Settings → Secrets and variables → Actions → Variables**, add
   `APP_URL` with your Render address.

On startup the app creates its tables and registers its own Telegram webhook, so there's nothing
else to configure.

---

## 🔏 Privacy

The bot stores each learner's Telegram first name and chat ID, their progress, attempts and
lessons, and their last few messages. Messages are sent to Groq to generate replies. `/privacy`
explains this inside the bot, and `/reset yes` deletes all of it.

## 📄 License

[MIT](LICENSE): use it, fork it, learn from it. A link back is appreciated.

<div align="center">

<br/>

**Built by [Prerna Pandey](https://github.com/Prernanchan)** · if it helped you learn, a ⭐ makes my day

</div>
