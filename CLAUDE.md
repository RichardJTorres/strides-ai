# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Working Style

- **Work from a queue.** Treat all work as a queue of todos. When I propose tweaks, changes or corrections, append them to the queue — do not break the queue to suddenly prioritize my correction. Only stop when 100% of the queue is truly clear.
- **Mistakes are not your fault; don't apologize.** You are an LLM. A mistake always means a gap or issue in the instruction files. Describe which problem in the instruction files caused the mistake and suggest the fix. Be solution oriented.
- **YAGNI.** Don't overengineer. Never expand scope without permission, but do suggest possible scope improvements when they make sense. All work must be justifiable. Assess where the project sits on the scale from "quick and dirty" to "production grade" and scale the amount of engineering to match.
- **Fresh-eyes review.** Always spin up a sub agent with minimal context, using a cheap model, whose job is to review your changes and sus out possible problems (including whether documentation was updated to match any user-facing or architectural changes).

## Documentation Sync

Keep documentation in sync with code in the **same commit/PR** whenever you add, remove, or change user-facing behavior, configuration, routes, or architecture. Before finishing a task, check this map and update every affected file:

| Area changed | Docs to check and update |
|---|---|
| Env vars, defaults, startup checks (`strides_ai/config.py`, `api/deps.py`, `api/server.py`) | `.env.example`, `README.md` (Configuration), `CLAUDE.md` (Environment variables), `docs/getting-started.md` (if setup/provider related) |
| Navigation, tabs, default route, UI pages or controls (`web/src/App.tsx`, `web/src/nav.ts`, `web/src/pages/**`) | `docs/tutorial.md`, `docs/getting-started.md` (if onboarding/settings), `README.md` (Features / Project layout), `CLAUDE.md` (Frontend) |
| Calendar entry kinds, workout types, guardrails (`strides_ai/kinds.py`, `training_state.py`, `compliance.py`) | `CLAUDE.md`, `docs/tutorial.md`, `README.md` |
| API routes, SSE sentinels, LLM tools, chat limits (`api/routers/**`, `lookup_tools.py`, `backends/**`, `budget.py`) | `CLAUDE.md`, `README.md` (if `CHAT_LIMITS` or user-facing behavior changed), `.env.example` |
| Analysis metrics, gating, insights, progress (`analysis.py`, `decoupling.py`, `insights.py`, `progress.py`) | `CLAUDE.md`, `docs/getting-started.md`, `docs/tutorial.md` |
| Docker, compose, VM deploy scripts (`Dockerfile`, `docker-compose.yml`, `deploy/**`) | `docs/deploy-gcp.md`, `README.md` (Docker), `CLAUDE.md` (Docker) |

`tests/test_docs_sync.py` (run via `make test` and pre-commit) enforces structural invariants (env vars, calendar kinds, `CHAT_LIMITS` keys, doc links, and frontend tabs); prose accuracy is verified during fresh-eyes review.

## Commands

```bash
# Install everything
make install          # creates .venv and installs Python + Node deps

# Development (both processes)
make dev              # starts API on :8000 + Vite frontend on :5173

# Individual processes
make api              # FastAPI only (uvicorn, :8000)
make web              # Vite dev server only (:5173)

# Tests & formatting
make test             # runs pytest tests/ -v, then the frontend tests (cd web && npm test)
```

`make install` is idempotent — it uses file-based Make targets (`$(VENV)/bin/activate`, `web/node_modules`) so it only re-runs what's stale. It also installs pre-commit hooks; the hook runs `make test` on every commit.

**Formatting:** Black with `line-length=100`, `target-version=py311`. No linter beyond that.

There is no CLI entry point — the package only exposes `strides-ai-web` → `strides_ai/api/server.py:main`.

## Git Commits

Use [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) for all commit messages:

```
<type>[optional scope]: <description>
```

Common types: `feat`, `fix`, `refactor`, `docs`, `style`, `test`, `chore`.

Examples:
- `feat(calendar): add nutrition advice for planned workouts`
- `fix(db): handle missing elevation_m column on existing installs`

## Architecture

### Web interface and shared backend

```
strides-ai-web  (Web)  →  api/app.py  →  deps.py (backend init)  ─┐
                                                                    ├─→  backends/{claude,gemini,openai,ollama}.py
                                                                    └─→  db/ / profile.py / sync.py
```

The Python package has one entry point (`pyproject.toml`): `strides-ai-web` → `strides_ai/api/server.py:main`.

### LLM backends (`strides_ai/backends/`)

`BaseBackend` (ABC) defines two methods:
- `stream_turn(system, user_input, on_token, attachments) → (text, memories, plan_changes)` — stateful; appends to `self._history`. Handles `save_memory`, `update_profile` and `update_training_plan` tool calls in a loop that the shared turn policy (below) bounds. `update_training_plan` lets the coach create (a `set` item without `id`), patch (a `set` item with the entry `id` shown in its prompt) or remove (`delete` of ids) calendar entries — workouts, races, events, rest, travel — applied as one atomic change set; the result names the id of every entry it created and updated or removed (bounded: at most 31 operations per call, at most 5 warnings or reasons of 200 characters, then "and N more"). Used to generate a training block or change part of one.
- `stateless_turn(system, user_input, on_token) → text` — one-shot, no history, no tools. Used for activity deep-dive analysis.

Besides the three write tools, every backend offers four **read-only lookups**, specified once in `strides_ai/lookup_tools.py` (`READ_TOOLS`): `search_activities` (whole history; filter by sport, dates, name, distance and elevation ranges in the athlete's units, widened by half a display step so a value read off a table matches itself; sort by date, distance, elevation or duration; up to 20 rows in the training-log format; `similar_to` a date or id finds the same route done before, below), `get_weekly_totals` (up to 52 Monday–Sunday weeks of hours, distance, climbing), `get_progression` (up to 60 months of one sport, `progress.monthly_progression`) and `get_calendar` (entries with ids between two dates, up to 62 days). Each backend renders them into a module-level `READ_TOOLS` in its provider format (Gemini takes the JSON Schema as `parameters_json_schema`), `BaseBackend._tool_definitions()` returns write + read tools and every request site uses it, so what is counted against the budget is what is sent. `run_read_tool` is pure apart from the loaders it is given, deterministic and bounded, and returns argument problems as `Error: ...` text. The mode prompts (`modes.LOOKUP_RULE`) tell the coach to look before saying it cannot find something and never to state a superlative ("longest", "first", "never") without querying. The endurance prompts add `modes.PROGRESSION_RULE` for "how have I progressed": capacity from `get_progression` first, then comparable sessions (same route, else ranges) judged against the typical match, by HR, zones, suffer score and climbing, never speed alone on a bike or hills (steeper routes make a fitter rider slower) and never the EFF score on a ride.

**Same-route matching** (`strides_ai/route_match.py`, pure): decodes the Strava summary polyline kept in `raw_json`, resamples each track to 80 points, and scores `overlap` as the smaller share of either track's points within 250 m of the other (direction ignored; privacy zones make it a lower bound). Start/end point plus distance is not enough, since home-based loops of similar length all look alike. `similar_to` takes a date (the longest outdoor run or ride that day: the training log shows dates, not ids) or an id, compares outdoor activities of the target's sport within ±25% of its distance, and returns those with at least 50% overlap, most first.

`update_training_plan` refuses instead of guessing: a `distance` / `elevation` without a valid `distance_unit` / `elevation_unit` (`km`|`mi`, `m`|`ft`), a non-numeric value, a non-object item, or a `delete` of an id that does not exist rejects the whole call (legacy `distance_km` / `elevation_m` still work). On success the result reads the calendar back: one line per created / updated / removed entry (`coach.entry_summary`: id, weekday date, type, measurements in the athlete's units, intensity), and says when a structured workout was not kept. A guardrail check that cannot run is reported as "Not checked", never passed silently. `BaseBackend._run_call` turns any other exception from a tool into an `Error: ... failed` result (cancellation and budget stops still propagate), so a bad argument shape cannot end the turn. A duplicate `save_memory` returns "Already saved" and is not reported to the athlete as saved.

Select backend with `PROVIDER=claude` (default), `PROVIDER=gemini`, `PROVIDER=openai`, or `PROVIDER=ollama`.

### System prompt assembly (`strides_ai/coach.py`)

`build_system()` returns a `ContextPrompt` (`budget.py`) of **required** parts (`Required`: base instructions with units, the plan-chunk rule, profile, calendar constraints, coach voice, protected notes, training state, workouts in the next `WORKOUT_DETAIL_DAYS` days, each with its entry id, notes and route verdict) and **reducible** parts (`Reducible`: other notes, workouts beyond 14 days up to `PLANNED_WORKOUTS_WINDOW_DAYS`, the analysis guide + streak/records + plan compliance group, the recent-activities table, the older-activity summary), then the date/time as `tail`. A note is protected when `memory_context.is_protected` (category `injury` or status `temporary`); the others are ranked by `memory_rank_key`. `BaseBackend.prepare_turn` runs `context_builder.select_context`: it rejects (HTTP 413, before anything is saved) when the required context alone exceeds `Limits.context_target`; otherwise each reducible starts at its fullest level within its cap (a share of the target: history 35%, activities 25%, other notes 15%, later workouts 10%, older summary 10%, guide group 5%) and, if the total is over the target, the fixed `LADDER` lowers them in order until it fits. Omissions are labelled in a "Context Omitted" section. Admission returns a `PreparedPrompt`: the stable text, then the date/time (Claude sends them as two system blocks with the cache breakpoint on the first). A new context section needs a `Required`/`Reducible` key in `build_system`, and a reducible one a cap and ladder placement. Plain-string prompts (tests, one-off callers) are one required part.

`build_initial_history()` seeds no activity data: it recalls the last 40 messages (`RECALL_MESSAGES`), with the athlete's messages prefixed `[sent Sat 2026-11-14 18:28]` (local time, `dates.local_stamp`) so "tomorrow" in an old exchange is read against the day it was said. The system prompt carries the 30 most recent activities and aggregates of older ones; everything else is reachable only through the read tools (see "LLM backends"). Every date the prompt shows carries its weekday (`dates.fmt_day`, "Sat 2026-11-14"), races and blocked days say how far away they are, and the Current Date section gives the ISO date and the Monday–Sunday week, so the model never does calendar arithmetic.

### Limits and turn policy (`strides_ai/budget.py`, `backends/base.py`)

`Limits.derive(profile, overrides)` builds a turn's limits from the model (window W, max output M): `round_max_tokens`, `reply_reserve`, `turn_output_ceiling`, `context_target`, `input_ceiling`, `tool_rounds` (5, plus one reply round), `tools`, `retries`, `first_event_s` / `stream_idle_s` (client timeouts), `round_deadline_s` / `reply_deadline_s` / `turn_deadline_s`. `CHAT_LIMITS` overrides go up or down, are validated at startup in `Settings` (`normalize_limits`), clamped to the model with a warning, and the old keys (`output_tokens`, `total_output_tokens`, `input_tokens`, `rounds`) are aliases. `prepare_turn` calls `select_context` against `context_target`, while in-turn rounds check estimated input against `input_ceiling`.

Every backend's loop starts a round with `BaseBackend._begin_round(system)`, which asks `TurnBudget.plan_round` for a `RoundPlan`: a tool round (`max_tokens = round_max_tokens`) only while tool rounds and tool calls remain, `remaining >= round_max_tokens + reply_reserve`, estimated input `<= input_ceiling` and `turn_deadline_s - elapsed >= round_deadline_s + reply_deadline_s`; otherwise the tool-less **reply round** (`max_tokens = min(round_max_tokens, max(remaining, reply_reserve))`, an app note after the tool results; tools off per provider: Claude/OpenAI `tool_choice` none, Gemini `FunctionCallingConfig` NONE, Ollama omits `tools`), or `TurnStop` when even that does not fit the window. `_end_round` runs no tool calls of a cut-off response (Claude `max_tokens`, OpenAI `length`, Gemini `MAX_TOKENS` / `MALFORMED_FUNCTION_CALL`, Ollama `length`) or of a reply round; `_run_call` answers every call (unparseable arguments, "Not executed: tool limit reached", unknown tool) so history stays valid. Backends call `_on_event()` on every stream event (cancel + deadline checks), and wrap their `httpx`/`httpx2` connection pool's network backend (`BaseBackend._attach_cancellable_transport`) so blocked reads poll `cancel_event` and abort within ~100 ms. Output past `turn_output_ceiling` is recorded (`output_overshoot`), not enforced. The stop code (`round_limit`, `tool_limit`, `output_ceiling`, `input_ceiling`, `deadline`, `retry_limit`, `truncated`; a stalled stream is a `deadline`) is stored as the turn's notice and the record's stop reason. Claude requests carry `cache_control` ephemeral (automatic caching).

`scripts/replay_chat.py` (`strides_ai/replay_chat.py`) replays ten fixed coach questions on a copy of the database (`STRIDES_DATA_DIR` in a temp dir) and reports stop reason, calendar-write validity, sections and timings. It calls a real provider (about $2), so it needs `--confirm-cost`; ask before running it.

### Per-turn record (`strides_ai/turn_record.py`)

Every chat turn stores what it sent and why it stopped in `chat_turns.budget_json`: each context section's kind (required/reducible), level, cap and size, retained history (pairs), the `ladder` steps applied, the required-context estimate, per-round sizes and timings, retries, stop reason. Sizes and timings only, never content. `TurnBudget` owns a `TurnRecord` and feeds it from `request()` / `usage()` / `tool()`; `prepare_turn` leaves the admission facts on `backend._admission`; the coordinator stores the record on success and failure. Read it at `GET /api/chat/turns/{id}/budget` (deliberately not part of `/chat/active`). `scripts/context_report.py --mode <mode>` runs the same assembly and admission offline. Section keys come from the `Required` / `Reducible` parts in `build_system`.

### LLM usage log (`strides_ai/db/usage.py`, `strides_ai/backends/pricing.py`)

Each chat turn and each one-shot call writes one `llm_usage` row (so "calls" in the UI means turns for chat). A chat row sums the turn record's rounds in `conversations._record_usage`, whether the turn succeeded or failed; a round stopped mid-stream reports nothing, so a stopped turn can undercount. One-shot calls through `BaseBackend.stateless_turn(..., source=...)` (`deep_dive`, `insights`, `memory_review`, `nutrition`, `plan_generation`, `route_analysis`, `what_if`). Backends implement `_stateless_turn` and return `(text, Usage | None)`; the public method does the logging. A token column is NULL when the provider did not report it, never 0. Writes go through `usage.record_safely`, which never raises, so a usage row can't cost the caller its reply. A new `stateless_turn` caller must pass its own `source`. Cost is computed on read from `pricing.py` (USD per million tokens, an estimate): Claude models have USD pricing, Ollama is `$0`, and unpriced cloud models (OpenAI, Gemini) or unreported tokens give `None`, shown as "—". `GET /api/usage?days=` returns totals and per-day / model / source breakdowns; the Settings page renders it (`web/src/pages/UsagePanel.tsx`).

### What a turn changed: mutation log, receipt, notice (`strides_ai/db/mutations.py`, `strides_ai/turn_notice.py`)

Every change a chat turn makes is logged in `chat_turn_mutations` in the **same transaction** as the change (`calendar.apply_changes` and `memories.save` take `turn_id`; the coordinator sets `backend.turn_id`). A profile proposal is logged as `pending` (nothing is saved until the athlete accepts it). `build_receipt(session, turn_id)` is the only source of the receipt, stored in `conversations.receipt_json`; `conversations.notice` holds how the turn ended (`truncated`, `limit`, `failed`, `interrupted`, `cancelled`). Both are kept out of `content`, which holds only the model's words. Wording lives in `turn_notice.py` and is rendered on read: `/api/history` returns `notice_text` / `receipt_text` (the receipt only when there is a notice), the stream sends `[NOTICE]`, and `build_initial_history` replays a notice as `[App note: …]` after the reply. `recover_interrupted_turns` builds the receipt from the log for turns a restart left running. Backends set `self._budget.notice` instead of appending text to the reply.

### Training state (`strides_ai/training_state.py`)

One deterministic view of load that the coach prompt, plan generation, the `update_training_plan` guardrails, Insights and the Calendar / Analytics UIs all read. **Load is moving time in hours** (`LOAD_UNIT = "h"`), all sports summed, logged and planned: distance is not used, so a long climbing day is not undercounted and a run hour and a ride hour add up. Planned entries count by `duration_min` (a race by its goal time); an entry with no duration is listed as unscored, never guessed, so a race with no goal time leaves its week reading low. ATL (7 d) and CTL (42 d) are exponentially weighted; the fatigue/fitness ratio is shown as context and is **never a violation** (its injury evidence does not survive re-analysis). Every soft note (`ramp_high`, `no_recovery_week`, `run_spike`, and an easy shakeout ≤ 45 min on race day) is advisory; blocked days and non-shakeout workouts on race days are hard. Priority `A` `event` entries also mark their week as a race/peak-event week, while allowing workouts alongside them.

`week_series` (pure, shared with Insights) decides each week: **off weeks** (below 60% of the median of the 8 weeks before, or 80% with a travel entry; a low race week is `race`; future weeks with nothing planned are `unplanned`) are set aside, but more than 2 in a row are a `layoff` and count, so a return to old volume after a real layoff reads as the ramp it is. The **ramp** is against the mean of the last 4 normal weeks within 8 (needs 3, else `None`). That comparison is cumulative (a steady g%/week build reads ~2.5 x g), so `RAMP_ELEVATED` 20 / `RAMP_HIGH` 30 are ~8% / ~11% a week, and a week is never flagged unless it is also 1 h above the reference or when it holds a race. **Recovery** is 3:1 loading: a loading week is +5% and 15 min or more, a down week is an off week or -20% or less, and the 4th loading week in a row is `no_recovery_week`. **Run spike**: a planned run more than 10% and 10 min over the longest run of the previous 30 days (actual + planned; skipped in cycling mode) — the best-evidenced running injury signal. Weeks before the athlete's first activity are "no data", not zero weeks. The state also carries `typical_week` and `capacity` (`proven_week` = median of the 3 biggest normal weeks of the last 12; longest run / ride in 30 and 90 days; recent off and layoff weeks), all shown to the coach. `coaching_principles.PLANNING_PRINCIPLES` (sourced, endurance modes only) is a required part of the coach prompt and of the plan-generation system prompt: start from the proven level, return to it within 1–2 weeks after a short break, 3:1 loading where an off week is the down week, long-session progression to race demand, and notes are advisory. The prompt header names which sessions count in the mode (running mode: runs, not rides). The calendar's `/training-state` returns `unit: "h"`; the frontend labels load from it.

`apply_changes` raises on any change key other than create / update / delete (a wrong shape was once checked against an unchanged plan without anyone noticing), and `check_plan_changes` is `violations_introduced` over the states before and after. The generate-plan guardrails check `{"create", "delete"}`, deleting the existing workouts in the range to model the modal's default Replace; Append is not modelled. After them, `block_volume_note` sums each full week of the generated block from its own durations and, for a block of 3+ full weeks whose biggest week is under 90% of `proven_week`, adds a warning with the real weekly hours (the model states totals it does not add up). `changes_from_ops`, `describe_planned_load` and `violations_introduced` also feed "What if" (below).

### Conversation persistence

- **Conversation history**: last 40 messages stored in SQLite, re-injected at session start.
- **Memories**: structured facts (category + content) saved by LLM tool calls, always injected into system prompt.
- **Profile**: one unified athlete profile shared by every mode (`strides_ai/profile.py`), stored as one JSON row per section in the `profiles` table: `shared` (personal, goals, availability, injuries, nutrition, notes, `coach_voice`) plus `running` / `cycling` (since, volume, focus, background, bests, gear). A mode only picks which discipline sections the coach sees in full (`DISCIPLINES_BY_MODE`; hybrid = running + cycling); other disciplines are summarised under "Also trains". Edited per section via `PUT /api/profile/{section}` (merge, never whole-document overwrite). Max HR lives only in `personal.max_hr` (`db.get_max_hr()`). Races are race entries on the calendar, not part of the profile. The coach proposes edits with the `update_profile` tool; nothing is written until the athlete accepts the `[PROFILE_PROPOSAL]` card in chat. `alembic/versions/012` converts legacy per-mode rows (kept as `legacy:<name>`). Read fresh each request.

All local data lives in `~/.strides_ai/` (`activities.db`, `token.json`, `uploads/`).

Migration `025` removes HEVY activities after backing up affected databases. It clears race-result links to those deleted activities so the races remain editable; Strava activities and their race-result links are preserved.

### Coaching modes

Separate system prompts and conversation history per mode (the profile is shared). Activities filtered by `sport_type`: `RUN_TYPES = {"Run", "TrailRun", "VirtualRun"}`, `CYCLE_TYPES = {"Ride", "VirtualRide", "GravelRide"}`. Hybrid shows all. Conversation history is also mode-scoped; the profile is not.

### Web API (`strides_ai/api/app.py`)

FastAPI app; `app.state.backend` is created at startup via FastAPI's lifespan context manager (`deps.py`) for one-shot/stateless calls, while `ConversationCoordinator` constructs a fresh backend instance per accepted chat turn. `/api/chat` is SSE — a sync `stream_turn` thread writes tokens into a `queue.SimpleQueue`, which an async generator drains. The frontend parses `data:` lines and the `[MEMORIES]`, `[PLAN_UPDATED]`, `[PROFILE_PROPOSAL]`, and `[NOTICE]` sentinels sent after the response.

The Vite dev server proxies `/api` and `/uploads` → `localhost:8000` (`web/vite.config.ts`), so no CORS issues in dev. CORS is only for another origin: `CORS_ORIGINS` (comma-separated, default the Vite dev server, empty adds no middleware). When `web/dist` exists (or `STRIDES_WEB_DIST`), the API mounts it at `/` last, so one process serves the whole app; navigation is hash-based, so no SPA fallback. `GET|HEAD /api/health` is the unauthenticated liveness/readiness check (`SELECT 1`, 503 on failure).

### Docker (`Dockerfile`, `docker-compose.yml`)

Multi-stage: Node 20 builds `web/dist`, then `python:3.11-slim` installs the dependencies (read from `pyproject.toml`, own layer) and the source tree as an editable install in `/app`, because `db/engine.py` finds migrations at `<repo>/alembic` relative to the package. Runs as uid 1000 with `STRIDES_DATA_DIR=/data` (a volume), `CORS_ORIGINS=""`, `HEALTHCHECK` on `/api/health`. Startup still exits unless the Strava and provider keys are set. `docker-compose.yml` runs the GHCR image with data bind-mounted from `STRIDES_DATA_PATH`, published on loopback only (behind a tunnel or proxy, with `APP_PASSWORD` or an access layer as the login).

`api/security.py`'s `CrossSiteGuard` (pure ASGI) refuses a POST/PUT/PATCH/DELETE that a browser marks as started by another site (`Sec-Fetch-Site`, else `Origin` vs `Host`) with 403, since several endpoints take form or query input that needs no CORS preflight; requests without those headers (scripts, tests) pass. It adds `X-Content-Type-Options: nosniff` to every response. Chat images are saved under the extension of their content type (`config.IMAGE_EXTENSIONS`), never the uploaded name's.

### Units (`strides_ai/units.py`, `web/src/units.ts`)

Every stored measurement is SI-based: meters, s/km, m/km, kg, ml (`distance_km` on `WorkoutDetail`, `RaceDetail`, and `EventDetail` is the one km column). Nothing is ever stored in the athlete's display units. The `unit_system` setting (`metric` default | `imperial`, `settings` table, `GET/PUT /api/settings`) only controls display and what the coach is told.

- **Registry** — `units.py` defines `UnitSystem`, `Quantity` (one per canonical unit) and `convert` / `to_si` / `format_value`. All conversion goes through it; don't hand-roll `/ 1000` or `* 3.28`.
- **Models** — `MeasuredModel` (`db/models.py`): each model declares `__measurements__ = {field: (Quantity, scale)}` and gets `measurement(field, system)` / `measurements(system)`, plus `Model.measure_field(row_dict, ...)` for the plain dicts the formatters pass around. A new measured column = one declaration line.
- **Cascade** — routers resolve the setting once per request (`Depends(get_units)` in `api/deps.py`) and pass `units: UnitSystem` explicitly through every formatter and prompt builder (coach, modes, compliance, plan generation, route analysis, nutrition, deep dives). The system prompt is rebuilt every turn, so a switch takes effect on the next message; stored chat messages keep their original units.
- **LLM input** — `update_training_plan` and plan generation take `distance`/`elevation` in the athlete's units (plus `distance_unit`/`elevation_unit` on the tool) and normalize to SI server-side; legacy `distance_km`/`elevation_m` still work.
- **Profile body measurements** — `personal.height_cm` / `personal.weight_kg` are numbers (`Quantity.HEIGHT` shows ft + in in imperial). Older free-text `height`/`weight` is parsed on read by `body_metrics.normalize_personal()` (called from `db/profiles.get_fields`); unparseable text is kept in `personal.body_notes`.
- **`analysis_summary`** is deterministic, so `render_analysis_summary(row, units)` rebuilds completed summaries on read in the current units.
- **Frontend** — `units.ts` mirrors the registry; `UnitsContext` (`useUnits()`) is seeded from `/api/settings` in `App.tsx` and re-renders every consumer when the Settings page switches it. `tests/fixtures/unit_cases.json` is asserted by both `tests/test_units.py` and `web/units.test.mjs` (`npm test`) so the two can't drift.

### Analysis pipeline (`strides_ai/analysis.py`)

Two stages:
1. **Metric computation** (run automatically on sync): fetches Strava streams (heartrate, velocity, cadence, altitude), computes cardiac decoupling %, HR zone distribution (Z1–Z5), pace fade, cadence std dev, effort efficiency score (0–100), and elevation flags. Writes results back to the `activities` table. Produces a rule-based NL summary (no LLM) stored as `analysis_summary`. Cardiac decoupling (HR per unit of speed, second half vs first) is only a drift signal where speed tracks effort, so `decoupling.decoupling_validity(row)` marks it invalid for cycling (grade, wind, coasting and Zwift's virtual gradient set speed), hilly runs (above the "Hilly course" 100 ft/mi threshold) and activities under 20 minutes. Hilly-course decoupling is not computed, and migration 020 clears historical hilly values. Other raw values stay stored; every reader calls `gate_decoupling(row)`, which nulls it and sets `decoupling_na_reason` (chat attachment card, the log's `DECPL%` column as `n/a`, the analytics adapter so charts and insights never see it, `/api/activities` and the Activities page, the deep-dive brief). **Effort efficiency** (pace per heartbeat) has the same problem and its own gate, `decoupling.efficiency_validity` / `gate_efficiency`: never valid on a ride or a hilly course (duration does not matter). Its 0–100 score is min–max scaled over valid rows only (`db.activities.renormalize_effort_efficiency`, after every sync; migration 021 rescored history), so rides no longer stretch the runners' scale; invalid rows keep their raw value and a NULL score, and readers (log `EFF` column, card, summary, `/api/activities` with `efficiency_na_reason`, Activities page) show `n/a` with the reason. The aerobic-efficiency chart (`cardio.compute_aerobic_efficiency`) qualifies the same rows only, cycling mode and hybrid's ride half do not offer it, and Insights has no ride aerobic metric (not listed as missing either). The cardio training-log rows end with compact metric columns instead of a prose summary (`modes._analysis_columns`: CLIMB, FADE, DECPL%, Z1-2%, Z4-5%, EFF, HR?), documented for the model by `coach._analysis_guide_section`; `—` means no data, `n/a` means not valid.
2. **Deep dive** (on-demand via `/api/activities/{id}/deep-dive`): calls `backend.stateless_turn()` with downsampled stream data (60-sec intervals + inflection points). The prompt also carries the planned workout for that day and how it was scored (`activity_context.planned_workout_block`), so the report can judge the session against its intent. Result cached in `deep_dive_report`; re-triggerable.

Sync backfills up to 10 pending/unanalyzed activities per cycle. Strava 429 responses mark activities `analysis_status='pending'` for retry. Only a 404 means "no streams" (`skipped`, labelled manual). A network failure or another unexpected status raises `StreamFetchError`, so the row is marked `error` and its summary is kept. A 401/403 raises `StravaAuthError`, which stops the whole batch. `POST /api/strava/reanalyze?restart=true` (Settings → Reanalyse all) requeues every analysed activity (after a max HR change) and works through the queue until Strava rate-limits; without `restart` it only continues the queue (`sync.reanalyze` / `analyze_pending`).

### Calendar feature (`strides_ai/db/calendar.py`, `strides_ai/kinds.py`, `strides_ai/schedule.py`)

The calendar is a list of **entries** (`calendar_entry`: `id`, `date`, `kind`, `title`, `notes`). `kind` is `workout`, `race`, `event`, `rest`, `travel` or `other` and is immutable after create. Workouts, races, and events own a detail row (`workout_detail`: `workout_type`, `objective`, distance, elevation, duration, intensity, route, structure, nutrition; `race_detail`: `sport`, distance, `goal_time_s` / `goal_text`, `priority`, `result_activity_id`, route, nutrition; `event_detail`: `sport`, distance, elevation, duration, intensity, optional `priority`, route, nutrition). Several entries may share a date; everything is addressed by id. All writes go through `db/calendar.py`, which keeps the invariants: entry + detail in one transaction, at most **one scored workout per sport group per date** (so one activity can never be credited twice), `update_entry` is a patch (absent field = unchanged, `None` = clear), and `apply_changes(ops, request_id)` applies create / update / delete operations atomically and idempotently (deletes first, so a replace works). `apply_changes(..., dry_run=True)` runs the set with every one of those rules and rolls back, so "would this be accepted?" never duplicates a rule. The taxonomy (kinds, workout types, race/event sports, route/structure-capable, unscored, no-distance) lives only in `kinds.py`; `tests/fixtures/taxonomy.json` is asserted by both pytest and `web/taxonomy.test.mjs` so `constants.ts` cannot drift. Older consumers read a flattened row (`get_plan_rows`: entry + detail, `workout_type` = display string such as "Running Race" / "Running Event" / "Rest"); races and events for the coach, insights and the Profile come from calendar entries (`get_races`, `get_prefs()["races"]`, `get_prefs()["events"]`).

`Strength` (kettlebell, gym) is a workout type planned by `duration_min` alone (`NO_DISTANCE_WORKOUT_TYPES`: the planner hides distance and elevation). It is **scored by presence** like Cross-Training (`compliance` classifies it `AMBIGUOUS`: any activity logged that day credits it, whatever Strava calls it), so an unlogged Strength day is a miss for the streak, and its planned hours count as load in every mode. It shares one scored slot per day with Intervals and Cross-Training. Yoga is the only unscored type and contributes no planned load.

The `training_plan` table became `training_plan_legacy` (and `calendar_prefs.races` → `races_legacy`) in migration `015`, which writes a SQLite backup into `~/.strides_ai/backups/` first and aborts if it can't; a later migration drops the legacy tables once the cutover is verified. Nutrition / route analysis are cached per entry and cleared only when an input those prompts read changes (`inputs_hash`); an analysis write for stale inputs is rejected.

The chat coach writes through the `update_training_plan` tool (see "LLM backends"); writes are surfaced to the frontend as a `[PLAN_UPDATED]` SSE sentinel, shown as a "Calendar updated" confirmation in the chat UI.

Cycling workouts can also carry a structured (ERG-style) workout in `workout_detail.structure_json`, defined and validated only in `strides_ai/workout_structure.py` (`normalize_structure`; intensities are fractions of FTP, so no FTP is needed; a value of 10 or more is read as a percentage, never clamped to 200%). A valid structure is authoritative for `duration_min`; it is discarded on non-cycling types, and a patch that omits it leaves it alone. `GET /calendar/entries/{id}/zwo` exports it as a Zwift `.zwo`. Indoor Rides are prompted to carry distance + elevation (Zwift simulated climbing); the UI derives the climb ratio on read (`plannedClimbRate`), never stored.

**Travel blocks** are not a stored object: a trip is one `travel` entry per day, written by the UI as one bulk change set (`travelDays` / `travelOps` in `entryOps.ts`, at most 366 days; a day that already has travel with the same label is skipped). The Travel add form's "Ends on" date and the Shift-click `RangePanel` (add / remove travel, block / unblock days) are the two ways in. "No training these days" also adds the days to `blocked_days`; a travel entry alone never stops scheduling. `coach.entry_label_line` puts a travel / other entry's label in the coach and plan-generation tables.

API: `GET /api/calendar/entries`, `POST /api/calendar/entries`, `PATCH|DELETE /api/calendar/entries/{id}`, `POST /api/calendar/entries/bulk` (`{ops, request_id}`), `POST /api/calendar/what-if` (`{ops, question}`, `?llm=false` for the numbers alone), `POST /api/calendar/entries/{id}/nutrition|analyze-route`, `GET /api/calendar/route-preview`, `GET /api/calendar/kinds`, `GET|PUT /api/calendar/prefs`, `GET /api/calendar/training-state`, `GET /api/calendar/compliance`, `POST /api/calendar/generate-plan`. Date-keyed write endpoints no longer exist. The generic `workout_type` strings "Race" / "Running Race" / "Cycling Race" / "Rest" and a `description` field are still accepted on create and resolved server-side into kind + detail.

The Calendar UI lives in `web/src/pages/calendar/`. The grid is Monday-first by default, so each row is exactly one backend week (ramp, streak); the `week_start` setting (`monday` | `sunday`, `GET/PUT /api/settings`, Settings page) only changes the display, since the backend's weeks are always Monday–Sunday. The selected day is the URL (`#calendar/<date>`), not component state. `CalendarPage` owns range, drag state and `moveWorkout`; `useCalendarData` owns every fetch and the preference mutations; `DayPanel` owns the edit form and `saveWorkout` and is remounted (by key) on each selection, which is what resets it; `grid.ts` is pure and unit-tested. Entries are held as `Plan = Record<date, Entry[]>` and compliance by entry id; write behaviour (move, form → request body, accept-a-generated-block change set) lives in the pure helpers in `entryOps.ts`, which `web/calendar.test.mjs` tests directly. Dragging an entry is a date-only PATCH; accepting a generated block shows a replace / append choice and sends one atomic bulk request with a `request_id`.

A planned workout, race, or event can also have a route URL attached (`route_url`) — either a Strava or a RideWithGPS route, only shown/accepted for Running and Cycling types. `strides_ai/sources/routes.py` dispatches by domain to `sources/ridewithgps.py` (unauthenticated legacy `routes/{id}.json` endpoint, public routes only, no API key) or `sources/strava_routes.py` (authenticated with this app's existing Strava `read` scope — confirmed to work for *any* public route, not just the connected athlete's own; distinct from `sources/strava.py`, which handles activity sync/deep-dive). `POST /api/calendar/entries/{id}/analyze-route` fetches the route and asks the LLM (`strides_ai/route_analysis.py`) whether its distance/elevation/terrain actually fits the workout's stated goal, returning a `verdict`/`explanation`/`suggestion`. Cached in `route_analysis_json`; cleared when an input it reads changes, same as `nutrition_json`; `?force=true` regenerates.

### What if (`strides_ai/what_if.py`, `web/src/pages/calendar/WhatIfPanel.tsx`)

"What would this change do?" without saving it. The athlete builds an unsaved workout in the day editor (a new entry is a `create`, an edit, including swapping the type or duration, is an `update`: the body `currentBody()` builds is the one Save sends) and `POST /calendar/what-if` evaluates the operations the bulk endpoint takes (`_ops_from_body` is shared, so the preview runs exactly what Apply would). They go through `crud.apply_changes(dry_run=True)` first, so a change the calendar would refuse is refused with the same 400. Nothing is ever written.

`what_if.build_what_if_digest(rows, plan_rows, prefs, mode, units, today, ops)` is **pure and deterministic** and adds no metric formula: it builds the training state for the saved plan and for the changed plan (`training_state.changes_from_ops` maps the ops to the change set `apply_changes` reads, pinned to the coach tool's `_plan_ops` by a test) and diffs them. The contract is in the module docstring. In short: `changes[]` (rows go through `training_state.normalized_plan_row` first, so a structured ride's duration comes from its structure, as in storage) say why an entry the load model ignores moves nothing (`past`, `beyond_horizon`, `not_in_load`, `no_duration`, from `describe_planned_load`), so a zero is never shown without its cause; `metrics[]` carries only values that differ, with stable ids (`week.<monday>.volume`, `week.<monday>.ramp`, `load.peak_ratio`), `None` meaning unavailable; `violations.new` is `training_state.violations_introduced` (what the coach's own guardrails report) and `resolved` the conflicts the change removes; under 28 days of history the load metrics are omitted (`sufficient`, `missing`), never zero-filled. Mode comes from the app like `GET /calendar/training-state`, activities are mode-filtered, compliance is not in the digest.

With `llm` (the default) a tool-less `stateless_turn(source="what_if")` interprets the digest (`WHAT_IF_SYSTEM_PROMPT`, `build_what_if_prompt`: the digest, the profile, protected notes only, the question). `parse_what_if_response` drops metric ids the digest does not have and never lets the verdict be milder than the guardrails (`verdict_floor`). When something else has to move, `suggested` is one **complete alternative change set that replaces the athlete's** (no merge) in the `update_training_plan` shape; the router runs it through `_plan_ops`, the per-call cap, the bulk endpoint's own request model (`ChangeOp`, so a duration that is not a number or a structure that is not an object is refused by field name here, not with a bare 422 at Apply), a dry run and the guardrails, and any refusal or hard violation drops the whole set with the reason (`suggestion_rejected`), since half a move is worse than none. A coach failure returns 200 with `coach_error` and the digest intact. The blocking half runs in the threadpool (`run_in_threadpool`), not on the event loop that serves chat streams. The UI shows numbers from the digest only, never from model text; Apply sends the evaluated ops (or the alternative) as one atomic bulk request with a `request_id`, and a result is shown only while the form still builds the ops it was computed from. Not built, by design: caching, chat integration, a two-entry swap UI, intensity-weighted strength load.

### Charts insights (`strides_ai/insights.py`, `web/src/charts/InsightsCard.tsx`)

The Analytics page (formerly Charts; legacy `#charts` hashes still resolve) has an "Insights" tab, shown first, holding an analytical "Training Insights" card. `build_digest()` deterministically computes the metrics (last 4 full weeks vs the prior 8, in-progress week excluded, values formatted in the athlete's units), rule-based flags, next race and recent plan compliance — reusing `analytics.cardio` and `compliance`. The LLM (`stateless_turn`, user-selected backend) only interprets the digest into structured JSON (`status`, `headline`, `findings`, `recommendations`, each citing digest metric ids; unknown ids are dropped by `parse_insights_response`). The UI renders figures from the digest, never from model text.

`GET /api/charts/insights` returns the live digest + cached report + `stale` (never calls the LLM); `POST` generates (`?force=true` to bypass a fresh cache). The cache lives in the `settings` table under `charts_insights:{mode}:{unit_system}` and is invalidated by `digest_fingerprint` (activity count/latest id/date, unit system, ISO week). ATL/CTL are hours of moving time per day (`cardio.LOAD_UNIT`), so the load flag uses the ATL/CTL ratio rather than a TSB threshold. The digest's `volume.ramp` uses `training_state.week_series`, the same rule as the coach's Training State (travel and race weeks from the plan). Bump `insights.DIGEST_VERSION` whenever the digest's rules or units change: it is part of `digest_fingerprint`, so cached readouts written under the old rules are neither shown nor handed to the coach.

### Progress: streak, records and monthly progression (`strides_ai/progress.py`)

`GET /api/progress` is computed on read (nothing stored, no mode parameter) from every planned workout and every activity; `build_progress(plan_rows, activity_rows, today, units)` is pure. Weeks are Monday–Sunday. **Streak:** a week is hit when at least one scored plan day was done (completed or shortened) and at most `MAX_MISSES` (1) was missed; weeks with nothing scored pause it, more than two paused weeks in a row end it, and the in-progress week never counts (`this_week.status` says where it is heading). **Records:** per sport (`run`, `ride`), only once that sport has 6 activities and 28 days of history; ties go to the earliest; running pace/time PRs are computed locally from cached streams when available.

**Monthly progression:** `monthly_progression(rows, sport, months, today)` (pure, SI) gives per calendar month for `run` or `ride`: activities, moving hours, distance, climb, climb per km, and the month's longest and biggest-climb activity (ties as records; no duration peak, since a watch left running on a commute makes it meaningless). Months before the sport's first activity are omitted, later empty months are zeros. One series, two readers: the coach's `get_progression` and `GET /api/progress/months?sport=&months=` (1–60, default 24), drawn by `web/src/progress/ProgressionCard.tsx` on Analytics → Progress as two charts on one month axis (hours; longest or most climbing), with a table view and an "Ask coach about this" draft. Shaping lives in `progression.ts` (tested by `web/progression.test.mjs`).

Plan compliance has one entry point, `compliance.compliance_for_range(...)`, and always takes **all** activities, never a mode-filtered list. Each `DayCompliance` carries its `entry_id`; an activity is credited to at most one entry per day (race results first, then sport-specific workouts, then sport-ambiguous ones). A race is never scored: it is neutral (`unscored`, so it can't break a streak) until the athlete links the activity (`result_activity_id`); travel and other entries are not planned training. The streak counts scored workouts, so adding a race, rest or travel entry never changes the miss allowance — the plan is shared across modes, so filtering would turn a completed planned ride into "missed" in running mode. The coach, Calendar, Insights digest and progress all go through it.

### Strava sync (`strides_ai/sync.py`)

Incremental by default — stops at the first activity ID already in the DB. Full sync re-fetches all pages. Cadence is doubled (Strava sends half-cadence). Pace derived: `moving_time_s / (distance_m / 1000)`. OAuth2 in `auth.py` — tokens stored in `~/.strides_ai/token.json`, auto-refreshed. Connecting is a browser flow only (`api/routers/strava_auth.py`): Settings links to `GET /api/strava/connect`, which sets a `state` cookie and redirects to Strava; `GET /api/strava/callback` checks the state, exchanges the code and redirects to `/?strava=<result>#settings`. The redirect URI is `PUBLIC_URL` + `/api/strava/callback` (else the request's own base URL; the Vite proxy keeps the browser's Host). With no token, `get_access_token` raises `StravaNotConnected` (a sync returns 503 "connect it in Settings"); nothing opens a browser or listens on another port.

### Login (`strides_ai/api/login.py`)

Off unless `APP_PASSWORD` is set. Then a pure ASGI middleware returns 401 for every `/api/*` and `/uploads/*` path except `/api/auth/{session,login,logout}` and `/api/health`. The session cookie (`strides_session`, HttpOnly, SameSite=Lax, Secure when `PUBLIC_URL` is https) is `<expiry>.<HMAC>` keyed by the password and a random secret in `DATA_DIR/session_secret`, so changing the password signs everyone out. `web/src/LoginGate.tsx` wraps the app and shows the sign-in form; `fetchJson` reloads on a 401. An access layer in front (Cloudflare Access) is the documented alternative.

### Environment variables (`.env`)

| Variable | Required for |
|---|---|
| `STRAVA_CLIENT_ID` / `STRAVA_CLIENT_SECRET` | All modes |
| `PROVIDER` | Optional; `claude` (default), `gemini`, `openai`, or `ollama` (used until a provider is saved in Settings) |
| `ANTHROPIC_API_KEY` | `PROVIDER=claude` (default) |
| `GEMINI_API_KEY` | `PROVIDER=gemini` |
| `OPENAI_API_KEY` | `PROVIDER=openai` |
| `CLAUDE_MODEL` | Optional; defaults to `claude-sonnet-4-6` |
| `GEMINI_MODEL` | Optional; defaults to first model returned by the Gemini API (adapter fallback: `gemini-2.5-flash`) |
| `OPENAI_MODEL` | Optional; defaults to `gpt-4o` |
| `OLLAMA_MODEL` | Optional; defaults to first pulled model from Ollama |
| `OLLAMA_HOST` | Optional; `PROVIDER=ollama` (default: `http://localhost:11434`) |
| `THINKING_EFFORT` | Optional; `off` / `low` / `medium` (default) / `high` — chat thinking effort for every provider (`CLAUDE_THINKING_EFFORT` is the old name) |
| `CHAT_LIMITS` | Optional; JSON overrides for per-turn limits (validated at startup) |
| `PORT` | Optional; defaults to `8000` |
| `STRIDES_DATA_DIR` | Optional; local data directory (default: `~/.strides_ai`) |
| `STRIDES_WEB_DIST` | Optional; built frontend directory to serve (default: `<repo>/web/dist`) |
| `PUBLIC_URL` | Optional; the browser-facing address. Sets the Strava callback and Secure cookies |
| `APP_PASSWORD` | Optional; turns on the login screen. Set it whenever the app is reachable by others |
| `CORS_ORIGINS` | Optional; comma-separated allowed origins (default: `http://localhost:5173`; empty disables CORS) |
| `API_DOCS` | Optional; `true` serves `/docs`, `/redoc` and `/openapi.json` (off by default) |

Copy `.env.example` to `.env` to get started.

### Frontend (`web/`)

React 18 + TypeScript + Tailwind CSS + Vite + recharts. Navigation uses `location.hash` — no router dependency. `web/src/nav.ts` owns the grammar `#<tab>[/<param>]` (default tab: `#today`; `#activities/<id>`, `#calendar/<YYYY-MM-DD>`, `#analytics/<section>`; invalid params are dropped): link with `hrefFor` / `navigate`, never a hand-written hash. The **Today** landing page (`web/src/pages/today/`) aggregates today's planned entries (with inline nutrition, route check and `.zwo` export), status strip (next race, load, streak), most recent activity with inline RPE (1–10) & notes (`PATCH /api/activities/{id}/notes` accepts both `notes` and `perceived_exertion`), and context-aware coach prompt starters. The **Activities** page shows all sports by default with an optional **Mode Only** toggle (hidden in Hybrid).

Shared UI lives in `web/src/ui/` — use it instead of hand-rolling Tailwind per page: `Button` (primary takes the mode accent), `Modal` (labelled, Escape, focus handling), `Spinner`, `LoadingState` / `ErrorState` / `EmptyState` / `Notice` (`states.tsx`), `LoadRatioBar` (`loadRatio.ts`, ATL/CTL ratio range gauge), `PageHeader`, `formatDate` / `formatDuration` (`format.ts`), and `fetchJson` / `useApi` (`api.ts`), which throw on non-2xx so a failed request can't render as empty data. The mode theme is defined once in `ui/theme.tsx` and read with `useTheme()`; it is also exposed as the `--accent` CSS variable.

Streak and records reach the UI through `web/src/progress/` (`useProgress`, `ProgressStrip` on the Calendar, `ProgressCard` in Analytics → Progress, `NewRecordBanner` in chat). Pages hand things to the chat through `pages/chatActivityHandoff.ts` (one-shot sessionStorage, never a URL, so a reload cannot re-fire it). Vite HMR picks up React changes instantly; Python changes require a server restart.

File attachments (images as base64, text as UTF-8) are uploaded to `~/.strides_ai/uploads/` and forwarded to `stream_turn` as `attachments`. Only Claude accepts them (`supports_attachments`). An attached activity (`activity_ids`) is not an attachment: its card is prepended to the message text, so every provider reads it.

### Coach accuracy safeguards

Guardrail previews preserve structured workouts and normalize their duration with the same structure validators used by calendar storage. This includes retained structures on duration-only updates, explicit removal, and invalid or unsupported structures. Calendar lookup rows and mutation receipts include bounded objectives and notes; automatic prompt context still limits detailed notes to the near-term window.

Weekly state and the insights ramp metric use one reference, recent normal weeks, and name the off weeks set aside (`set_aside`, Capacity), so the coach can tell travel from illness; a layoff of more than 2 weeks is never set aside. Moving time is a volume proxy, not intensity-weighted stress. Passing the decoupling exclusion gate does not establish a steady aerobic test: summaries, deep-dive briefs, and coach/insights instructions require steady aerobic context before inferring fitness. Insights digest version 5 (aerobic efficiency on non-hilly runs only) invalidates older interpretations.
