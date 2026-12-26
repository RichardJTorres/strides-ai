# Strides AI

A self-hosted AI endurance coach. Strides AI pulls your activity history from Strava into a local
SQLite database, analyses every activity, and gives you a coach you can chat with. The coach can
see your training, remember what you tell it, and write workouts straight onto your training
calendar.

It runs on your own machine. You bring the API keys: Claude (default), Gemini or ChatGPT in
the cloud, or any model you run locally with Ollama.

> **New here?** Start with the [Getting Started guide](docs/getting-started.md), then work
> through the [Tutorial](docs/tutorial.md).

## Features

- **Today dashboard.** Your landing view: today's planned session with inline nutrition, route
  check and `.zwo` export, a countdown to your next race, current training load and plan streak,
  your most recent activity with inline RPE (1–10) and notes, and context-aware prompt starters
  for the coach.
- **Coach chat.** A streaming conversation with a coach that sees your profile, your recent
  activities, your training load and your upcoming calendar. It can look up anything else in
  your history on its own (for example "my longest ride this year"). Each coaching mode keeps
  its own conversation.
- **Training calendar.** Plan workouts, races, events, rest days, travel and other entries. Ask
  the coach to plan a block, use **Generate block** to review a proposal before saving, or run a
  **"What if"** preview to see how an unsaved workout or event affects your load and guardrails
  before applying it. Planned workouts are matched against your Strava activities, so each one
  shows as completed, shortened or missed.
- **Activity analysis.** Every synced activity gets computed metrics: HR zones, pace fade,
  cardiac decoupling and an efficiency score (both only where meaningful), and climbing ratio,
  plus a short rule-based summary. Add notes (and RPE on Today), or run a **Deep Dive** for a
  full LLM write-up of one session.
- **Analytics.** A minimal, deterministic single-page view (no LLM): 26 or 52 weeks of
  intensity-stacked hours or climbing vs last year and your 42-day average, conditional **Race
  build** tracking whenever an upcoming race/event is on your calendar (demand vs longest sessions
  and weekly hours vs a past build), and your plan streak, personal records and month-by-month
  **Long-term progression**. Includes a data freshness header, quick sync, and automatic exclusion
  of unpaused slow ride recordings from time totals.
- **Athlete profile and memories.** One profile (goals, availability, injuries, max HR,
  per-sport background) is shared by every mode. The coach saves facts it learns as
  **memories**, which you can edit, date or delete. It can also propose profile edits, and
  nothing is saved until you accept them.
- **Planning helpers.** Nutrition advice per workout or event, route checks for Strava and
  RideWithGPS routes (with automatic distance and elevation preview), and `.zwo` export of
  structured indoor rides for Zwift.
- **Coaching modes.** Running, Cycling, and Hybrid (running and cycling). The mode chooses which
  activities the coach and analytics focus on and how the coach talks about them.
- **Metric or imperial.** Everything is stored once in SI units and converted for display and
  for the coach.
- **Usage tracking.** Settings shows the tokens used and the estimated cost of every LLM call,
  broken down by model, feature and day.

## Quick start

Prerequisites: Python 3.11+, Node.js 18+, a [Strava API application](https://www.strava.com/settings/api),
and an API key for one LLM provider (or a running Ollama install).

```bash
git clone https://github.com/RichardJTorres/strides-ai.git
cd strides-ai
cp .env.example .env      # add your Strava credentials and an LLM key
make install
make dev                  # API on :8000, web UI on :5173
```

Open <http://localhost:5173>, go to **Settings → Strava Sync → Connect Strava**, then
**Activities → Sync Activities**. The
[Getting Started guide](docs/getting-started.md) covers each step, including creating the
Strava app.

### Docker

The image builds the web UI and serves it from the API on one port, with all data in `/data`:

```bash
docker build -t strides-ai .
mkdir -p data && sudo chown 1000:1000 data   # the container runs as uid 1000
docker run -d -p 127.0.0.1:8000:8000 --env-file .env -v "$PWD/data:/data" strides-ai
```

Open <http://localhost:8000>. `GET /api/health` returns 200 when the app and its database
answer. [`docker-compose.yml`](docker-compose.yml) runs the published image on a server (see the
steps at its top). Keep the port on loopback and put a tunnel or reverse proxy in front of it,
with `APP_PASSWORD` or an access layer such as Cloudflare Access as the login, and `PUBLIC_URL`
set so the Strava callback comes back to the server (see
[Running it on a server](docs/getting-started.md#running-it-on-a-server)).

## Documentation

| Document | What it covers |
|---|---|
| [Getting Started](docs/getting-started.md) | Installing, configuring, connecting Strava, the first sync, troubleshooting |
| [Tutorial](docs/tutorial.md) | The main workflows: Today dashboard, chatting with the coach, building a plan, reviewing activities, tracking progress |
| [Deploying to Google Cloud](docs/deploy-gcp.md) | Running Strides AI on a free GCP `e2-micro` VM with Tailscale and automatic updates |
| [CLAUDE.md](CLAUDE.md) | Detailed architecture notes for contributors and AI coding agents (see also [AGENTS.md](AGENTS.md)) |

## Configuration

All configuration is in `.env`. See [`.env.example`](.env.example) for a commented template.

| Variable | Required | Purpose |
|---|---|---|
| `STRAVA_CLIENT_ID`, `STRAVA_CLIENT_SECRET` | Yes | Your Strava API application |
| `PROVIDER` | No | LLM provider: `claude` (default), `gemini`, `openai` or `ollama`. It applies until you pick a provider in **Settings**. From then on the saved choice wins. |
| `ANTHROPIC_API_KEY` | For Claude | |
| `GEMINI_API_KEY` | For Gemini | |
| `OPENAI_API_KEY` | For ChatGPT | |
| `OLLAMA_HOST` | No | Ollama address, default `http://localhost:11434` |
| `CLAUDE_MODEL` / `GEMINI_MODEL` / `OPENAI_MODEL` / `OLLAMA_MODEL` | No | Starting model per provider. Claude defaults to `claude-sonnet-4-6`, OpenAI to `gpt-4o`, and Gemini and Ollama to the first model the provider lists. You can also pick a model in **Settings**. |
| `THINKING_EFFORT` | No | `off`, `low`, `medium` (default) or `high`: how much the model reasons on each chat turn |
| `CHAT_LIMITS` | No | JSON overrides for per-turn limits (see [Advanced: chat limits](#advanced-chat-limits)) |
| `PORT` | No | API port, default `8000`. The Vite dev proxy always targets `localhost:8000`, so with `make dev` the UI only works if you leave this as 8000. |
| `STRIDES_DATA_DIR` | No | Where local data lives, default `~/.strides_ai` |
| `APP_PASSWORD` | On a server | Password for the login screen. Empty means no login, which is only safe on a machine nobody else can reach (see [Running it on a server](docs/getting-started.md#running-it-on-a-server)) |
| `PUBLIC_URL` | On a server | The address you open the app at, e.g. `https://strides.example.com`. Sets the Strava callback (`PUBLIC_URL/api/strava/callback`) and makes the login cookie Secure. Empty: taken from each request |
| `CORS_ORIGINS` | No | Comma-separated origins allowed to call the API from another origin. Default `http://localhost:5173` (the Vite dev server); empty disables CORS. The Docker image sets it empty, since it serves the UI itself. |
| `API_DOCS` | No | Set to `true` to serve `/docs`, `/redoc` and `/openapi.json` (off by default) |

### LLM providers

| Provider | Notes |
|---|---|
| **Claude** (default) | Key from the [Anthropic Console](https://console.anthropic.com). Settings shows estimated USD costs for Claude models (`$0` for Ollama; `—` for Gemini and ChatGPT). |
| **Gemini** | Key from [Google AI Studio](https://aistudio.google.com/apikey). |
| **ChatGPT** | Key from the [OpenAI platform](https://platform.openai.com/api-keys). |
| **Ollama** | No key. Run Ollama and pull a model that supports tool calling (for example `llama3.1` or `qwen2.5`). Small local models follow coaching instructions and tool calls much less reliably than the cloud models. |

At startup the server checks that the key for `PROVIDER` is set (Ollama needs none). Every AI
feature (chat, plan generation, deep dives, route checks, nutrition advice, "What if" coach
verdicts) uses the provider and model selected in Settings. Image and file attachments in chat
need Claude. Attaching an activity works with every provider.

## Your data

Everything is stored locally in `~/.strides_ai/` (or `STRIDES_DATA_DIR`):

| Path | Contents |
|---|---|
| `activities.db` | SQLite: activities and their analysis, chat history, memories, profile, calendar, settings, usage log |
| `token.json` | Your Strava OAuth token (refreshed automatically) |
| `session_secret` | Signs login sessions when `APP_PASSWORD` is set (created on first sign-in) |
| `uploads/` | Files you attach in chat |
| `backups/` | Database backups some migrations write before they change data |

Strides AI has no server of its own. Your data goes to Strava (to fetch activities) and to the LLM
provider you pick. Each chat turn sends your profile, memories, recent training and calendar to
that provider. Ollama keeps everything on your machine.

## Architecture

```
web/ (React + Vite, :5173)
   │  /api, /uploads (proxied in dev)
   ▼
strides_ai/
   ├── api/                           FastAPI app (:8000): app.py, routers/ (one per area), chat-turn coordination
   ├── coach.py, context_builder.py   build the coach's system prompt for each turn
   ├── backends/                      Claude, Gemini, OpenAI, Ollama behind one BaseBackend
   │      └── tools: save_memory, update_profile, update_training_plan
   │                 + read-only lookups (lookup_tools.py)
   ├── sources/                       Strava and route providers
   ├── analysis.py, recording_quality.py  per-activity metrics, deep dives, bad-recording duration gate
   ├── analytics/                     deterministic History, Race build, coverage
   ├── training_state.py              load (CTL/ATL), ramp, off weeks, capacity
   ├── coaching_principles.py         how the coach builds a block
   ├── compliance.py, progress.py     plan vs. actual, streak, records
   ├── insights.py, plan_generation.py, what_if.py  coach digest flags, plan generation, "What if"
   └── db/                            SQLModel + Alembic, SQLite in ~/.strides_ai
```

**How a chat turn works.** The frontend posts your message to `/api/chat`, which streams the
reply back over server-sent events. For every turn the server rebuilds the system prompt from
your profile, protected and ranked memories, training state, upcoming workouts, recent
activities and summaries of older ones. When the prompt is too large for the model, it drops
the lowest-priority sections first and says what it left out. The model can call tools in a
bounded loop: it can save a memory, propose a profile change, change the calendar (one atomic
change set per call, checked against training-load guardrails), or look things up in your full
history. Each turn stores a receipt of what it changed and why it stopped.

**Data flow.** Syncing pulls new Strava activities, fetches each one's streams and computes its
metrics. Everything the UI and the coach show (load, compliance, streaks, records) is computed
from that one database with deterministic code. The LLM interprets those figures but never
produces them.

[CLAUDE.md](CLAUDE.md) documents each subsystem in depth: units, calendar invariants, context
budgeting, the turn record and the usage log.

### Project layout

```
strides_ai/          Python package (FastAPI app, backends, analysis, db)
  api/routers/       HTTP endpoints by area (chat, calendar, activities, analytics, …)
  backends/          LLM provider adapters, model capability lookup, pricing
  db/                SQLModel models and data-access modules
  analytics/         History, Race build, coverage
  sources/           Strava, RideWithGPS / Strava routes
alembic/             database migrations (run automatically on startup)
web/src/             React frontend
  pages/             one folder or file per tab (today/, calendar/, profile/, analytics/, Chat.tsx, …)
  ui/                shared components (Button, Modal, Toggle, states, theme, api helpers)
  charts/, progress/ shared chart tokens/cards and streak/record/progression components
scripts/             context_report.py, replay_chat.py (developer tools)
tests/               pytest suite and shared fixtures
docs/                user guides and feature specs
```

## Development

```bash
make install   # venv + Python deps + Node deps + pre-commit hook (idempotent)
make dev       # API (:8000) and Vite (:5173) together; Ctrl+C stops both
make api       # API only
make web       # frontend only
make test      # pytest, then the frontend tests (npm test)
```

- Python changes need a server restart. Vite hot-reloads frontend changes.
- Run the API as a **single process**. Chat-turn coordination is in-memory.
- Formatting: Black, `line-length = 100`.
- Commits follow [Conventional Commits](https://www.conventionalcommits.org/). The pre-commit
  hook runs `make test`.
- Database migrations live in `alembic/versions/` and run automatically when the server starts.

Developer tools:

```bash
.venv/bin/python scripts/context_report.py --mode hybrid   # what the coach's prompt would contain, offline
```

`scripts/replay_chat.py` replays ten fixed coach questions against a copy of your database
with a real provider. It costs real money (about $2), so it requires `--confirm-cost`.

### Advanced: chat limits

Each chat turn is bounded: a few tool rounds followed by a closing reply, plus output and time
ceilings derived from the model's context window and maximum output. When a turn hits a limit,
the coach still replies, the app shows a notice saying why the turn stopped, and anything the
turn already saved is listed. `CHAT_LIMITS` overrides the limits, keyed by `default`, a provider
name or an exact backend label:

```dotenv
CHAT_LIMITS={"default":{"tool_rounds":3},"ollama":{"round_max_tokens":2000,"context_window":8192}}
```

Valid keys are `round_max_tokens`, `reply_reserve`, `turn_output_ceiling`, `context_target`,
`input_ceiling`, `context_window`, `tool_rounds`, `tools`, `retries`, `history_messages`,
`recent_activities`, `first_event_s`, `stream_idle_s`, `round_deadline_s`, `reply_deadline_s`
and `turn_deadline_s`. An unknown key stops the server at startup. A value beyond what the model
supports is clamped, with a warning in the log. The per-turn record of what was sent is at
`GET /api/chat/turns/{id}/budget`.

## Stack

FastAPI, SQLModel/SQLite, Alembic, httpx, and the `anthropic`, `google-genai` and `openai`
SDKs on the backend. React 18, TypeScript, Tailwind CSS, Vite and Recharts on the frontend.
