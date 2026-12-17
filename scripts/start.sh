#!/bin/sh
# Production entrypoint for Aetherlyn.
# Works in Docker, Render, Fly.io, Railway and plain systemd/VPS:
#   PORT=5000 sh scripts/start.sh
# Runs gunicorn (never the Flask dev server) and a light background backup loop.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

PORT="${PORT:-5000}"
BIND_HOST="${BIND_HOST:-0.0.0.0}"
WEB_WORKERS="${WEB_WORKERS:-1}"
WEB_THREADS="${WEB_THREADS:-4}"
WEB_TIMEOUT="${WEB_TIMEOUT:-30}"
RUN_BACKUPS="${RUN_BACKUPS:-1}"
BACKUP_START_DELAY_SECONDS="${BACKUP_START_DELAY_SECONDS:-120}"
BACKUP_INTERVAL_SECONDS="${BACKUP_INTERVAL_SECONDS:-21600}"

case "$BACKUP_START_DELAY_SECONDS" in ''|*[!0-9]*) BACKUP_START_DELAY_SECONDS=120 ;; esac
case "$BACKUP_INTERVAL_SECONDS" in ''|*[!0-9]*|0) BACKUP_INTERVAL_SECONDS=21600 ;; esac

# Prefer the project virtualenv when it exists; fall back to PATH (Render, Docker).
if [ -z "${GUNICORN_BIN:-}" ]; then
    if [ -x "$ROOT/.venv/bin/gunicorn" ]; then
        GUNICORN_BIN="$ROOT/.venv/bin/gunicorn"
    else
        GUNICORN_BIN="gunicorn"
    fi
fi

if [ -z "${PYTHON_BIN:-}" ]; then
    if [ -x "$ROOT/.venv/bin/python" ]; then
        PYTHON_BIN="$ROOT/.venv/bin/python"
    elif command -v python3 >/dev/null 2>&1; then
        PYTHON_BIN="python3"
    else
        PYTHON_BIN="python"
    fi
fi

if ! command -v "$GUNICORN_BIN" >/dev/null 2>&1 && [ ! -x "$GUNICORN_BIN" ]; then
    echo "[start] gunicorn not found; run: pip install -r requirements.txt" >&2
    exit 127
fi

if [ "$RUN_BACKUPS" = "1" ]; then
    (
        # The web process creates the database on import; give it a moment first.
        sleep "$BACKUP_START_DELAY_SECONDS"
        while :; do
            if "$PYTHON_BIN" scripts/backup_db.py; then
                echo "[backup] ok $(date -u +%Y-%m-%dT%H:%M:%SZ)"
            else
                echo "[backup] failed $(date -u +%Y-%m-%dT%H:%M:%SZ)" >&2
            fi
            sleep "$BACKUP_INTERVAL_SECONDS"
        done
    ) &
fi

# exec keeps gunicorn as the supervised process. The backup loop is a child of
# the same cgroup/container and is stopped with it.
exec "$GUNICORN_BIN" \
    --bind "${BIND_HOST}:${PORT}" \
    --workers "$WEB_WORKERS" \
    --threads "$WEB_THREADS" \
    --timeout "$WEB_TIMEOUT" \
    --access-logfile - \
    --error-logfile - \
    app:app
