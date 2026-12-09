# syntax=docker/dockerfile:1

# ── Stage 1: build the React frontend ─────────────────────────────────────────
FROM node:20-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ── Stage 2: the API, serving the built frontend ──────────────────────────────
FROM python:3.11-slim AS app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # All state (SQLite database, Strava token, uploads) lives here: mount a volume on it.
    STRIDES_DATA_DIR=/data \
    # The frontend is served from the same origin, so no cross-origin access is allowed.
    CORS_ORIGINS="" \
    PORT=8000

WORKDIR /app

# Dependencies first, in their own layer, so a code change does not reinstall them.
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/requirements.txt \
    && pip install -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

# The source tree stays in /app: migrations are found at /app/alembic relative to the package,
# and the built frontend at /app/web/dist.
COPY strides_ai/ ./strides_ai/
COPY alembic/ ./alembic/
COPY alembic.ini README.md ./
RUN pip install --no-deps -e .
COPY --from=web /web/dist ./web/dist

RUN useradd --create-home --uid 1000 strides \
    && mkdir -p /data \
    && chown strides:strides /data
USER strides
VOLUME ["/data"]

EXPOSE 8000

# Long start period: on a small shared-CPU VM the first start can take a couple of minutes.
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/health', timeout=4)"

CMD ["strides-ai-web"]
