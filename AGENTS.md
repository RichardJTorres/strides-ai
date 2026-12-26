# AGENTS.md

Repository rules for AI coding agents working in Strides AI. For deep subsystem architecture notes, read [CLAUDE.md](CLAUDE.md).

## Working Style

- **Work from a queue.** Treat all work as a queue of todos. Append new tweaks or corrections to the queue rather than dropping in-flight work.
- **Mistakes are instruction gaps.** Don't apologize — identify the gap in the instruction files or tests that allowed the mistake and fix it.
- **YAGNI.** Don't overengineer or expand scope without permission. Match engineering depth to where the project sits.
- **Fresh-eyes review.** Before finishing non-trivial changes, run a fresh-eyes review (minimal-context subagent on a fast/cheap model) to check for bugs, regressions, and documentation drift.

## Commands & Style

- `make install` — create `.venv`, install Python + Node deps and pre-commit hooks.
- `make dev` — API (`:8000`) + Vite (`:5173`).
- `make test` — `pytest tests/ -v`, then `cd web && npm test`.
- **Formatting:** Black (`line-length = 100`, `target-version = py311`).
- **Commits:** [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) (`feat`, `fix`, `refactor`, `docs`, `style`, `test`, `chore`).

## Documentation Sync Rule

**Documentation must stay in sync with code in the same commit/PR.** Whenever you add, remove, or change user-facing behavior, configuration, routes, or architecture, check every matching row below and update all affected files before finishing:

| Area changed | Docs to check and update |
|---|---|
| Env vars, defaults, startup checks (`strides_ai/config.py`, `api/deps.py`, `api/server.py`) | `.env.example`, `README.md` (Configuration), `CLAUDE.md` (Environment variables), `docs/getting-started.md` (if setup/provider related) |
| Navigation, tabs, default route, UI pages or controls (`web/src/App.tsx`, `web/src/nav.ts`, `web/src/pages/**`) | `docs/tutorial.md`, `docs/getting-started.md` (if onboarding/settings), `README.md` (Features / Project layout), `CLAUDE.md` (Frontend) |
| Calendar entry kinds, workout types, guardrails (`strides_ai/kinds.py`, `training_state.py`, `compliance.py`) | `CLAUDE.md`, `docs/tutorial.md`, `README.md` |
| API routes, SSE sentinels, LLM tools, chat limits (`api/routers/**`, `lookup_tools.py`, `backends/**`, `budget.py`) | `CLAUDE.md`, `README.md` (if `CHAT_LIMITS` or user-facing behavior changed), `.env.example` |
| Analysis metrics, gating, analytics, progress (`analysis.py`, `decoupling.py`, `recording_quality.py`, `analytics/**`, `insights.py`, `progress.py`) | `CLAUDE.md`, `docs/getting-started.md`, `docs/tutorial.md` |
| Docker, compose, VM deploy scripts (`Dockerfile`, `docker-compose.yml`, `deploy/**`) | `docs/deploy-gcp.md`, `README.md` (Docker), `CLAUDE.md` (Docker) |

### Automated checks

`tests/test_docs_sync.py` runs as part of `make test` (and pre-commit / CI) to catch structural drift in env vars, `CHAT_LIMITS` keys, calendar kinds, navigation tabs, and local doc links. Prose accuracy (UI labels, defaults, behavior) is verified manually and during fresh-eyes review.
