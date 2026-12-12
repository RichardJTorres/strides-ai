SHELL := /bin/bash
VENV  := .venv
PY    := $(VENV)/bin/python
PIP   := $(VENV)/bin/pip

# ── Default target ────────────────────────────────────────────────────────────
.PHONY: help
help:
	@echo ""
	@echo "  Strides AI"
	@echo ""
	@echo "  make install   Install Python and Node dependencies"
	@echo "  make dev       Run API + frontend together  (Ctrl+C stops both)"
	@echo "  make api       Run the FastAPI server only  (localhost:8000)"
	@echo "  make web       Run the Vite frontend only   (localhost:5173)"
	@echo "  make test      Run the test suite"
	@echo ""
	@echo "  Local background service (macOS launchd)"
	@echo "  make service-status  Show status of server & updater agents"
	@echo "  make service-logs    Tail server and updater logs"
	@echo "  make service-update  Pull origin/main, rebuild, and restart now"
	@echo "  make service-restart Restart the background server"
	@echo "  make service-start   Start/enable server & updater agents"
	@echo "  make service-stop    Stop/disable server & updater agents"
	@echo ""

# ── Install ───────────────────────────────────────────────────────────────────
.PHONY: install
install: $(VENV)/bin/activate web/node_modules

$(VENV)/bin/activate:
	python3 -m venv $(VENV)
	$(PIP) install --quiet --upgrade pip
	$(PIP) install -e ".[dev]"
	$(VENV)/bin/pre-commit install

# Re-run pip if pyproject.toml is newer than the venv marker
$(VENV)/bin/strides-ai-web: pyproject.toml $(VENV)/bin/activate
	$(PIP) install -e .

web/node_modules: web/package.json
	cd web && npm install --silent

# ── Run ───────────────────────────────────────────────────────────────────────
.PHONY: dev
dev: _check_env $(VENV)/bin/strides-ai-web web/node_modules
	@echo "Starting API on :8000 and frontend on :5173 — press Ctrl+C to stop both"
	@trap 'kill 0' INT; \
	 $(VENV)/bin/strides-ai-web & \
	 (cd web && npm run dev) & \
	 wait

.PHONY: api
api: _check_env $(VENV)/bin/strides-ai-web
	$(VENV)/bin/strides-ai-web

.PHONY: web
web: web/node_modules
	cd web && npm run dev


# ── Test ──────────────────────────────────────────────────────────────────────
.PHONY: test
test: $(VENV)/bin/activate web/node_modules
	$(PY) -m pytest tests/ -v
	cd web && npm test

# ── Local background service (macOS launchd) ──────────────────────────────────
LAUNCH_DOMAIN  := gui/$(shell id -u)
SERVER_PLIST   := $(HOME)/Library/LaunchAgents/com.strides-ai.server.plist
UPDATER_PLIST  := $(HOME)/Library/LaunchAgents/com.strides-ai.updater.plist
SERVICE_LOGDIR := $(HOME)/Library/Logs/strides-ai

.PHONY: service-status service-logs service-update service-restart service-start service-stop

service-status:
	@launchctl list | grep strides-ai || echo "No strides-ai launchd agents loaded."

service-logs:
	tail -f $(SERVICE_LOGDIR)/server.log $(SERVICE_LOGDIR)/updater.log

service-update:
	$(HOME)/.local/bin/strides-ai-local-update

service-restart:
	launchctl kickstart -k $(LAUNCH_DOMAIN)/com.strides-ai.server

service-start:
	launchctl bootstrap $(LAUNCH_DOMAIN) $(SERVER_PLIST)
	launchctl bootstrap $(LAUNCH_DOMAIN) $(UPDATER_PLIST)

service-stop:
	-launchctl bootout $(LAUNCH_DOMAIN) $(SERVER_PLIST)
	-launchctl bootout $(LAUNCH_DOMAIN) $(UPDATER_PLIST)

# ── Helpers ───────────────────────────────────────────────────────────────────
.PHONY: _check_env
_check_env:
	@if [ ! -f .env ]; then \
	  echo ""; \
	  echo "  No .env file found."; \
	  echo "  Run: cp .env.example .env  then fill in your credentials."; \
	  echo ""; \
	  exit 1; \
	fi
