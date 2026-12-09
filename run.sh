#!/usr/bin/env bash
# TT AutoManga launcher (macOS / Linux).
# First run bootstraps everything: a private .venv, backend dependencies and
# the built web UI. Later runs only start the server.
set -euo pipefail
cd "$(dirname "$0")"

PORT="${1:-5180}"
BASE="http://127.0.0.1:${PORT}"

echo "========================================"
echo "  TT AutoManga"
echo "========================================"
echo

if curl -fsS --max-time 2 "${BASE}/api/health" >/dev/null 2>&1; then
    echo "[i] Server already running: ${BASE}"
    exit 0
fi

if [ -x .venv/bin/python ]; then
    PY=".venv/bin/python"
elif command -v python3 >/dev/null 2>&1 \
        && python3 -c "import fastapi, uvicorn" >/dev/null 2>&1; then
    PY="python3"
else
    command -v python3 >/dev/null 2>&1 || {
        echo "[x] Python 3.10+ is required (python3 not found)."
        exit 1
    }
    echo "[i] Creating .venv and installing backend requirements..."
    python3 -m venv .venv
    .venv/bin/python -m pip install --upgrade pip
    .venv/bin/python -m pip install -r backend/requirements.txt
    PY=".venv/bin/python"
fi

if [ ! -f frontend/dist/index.html ]; then
    command -v npm >/dev/null 2>&1 || {
        echo "[x] Node.js 22+ is required to build the web UI (npm not found)."
        echo "    Install it from https://nodejs.org/ and run ./run.sh again."
        exit 1
    }
    echo "[i] Building the web UI (first run only, takes a minute)..."
    (cd frontend && npm ci && npm run build)
fi

echo "[i] interpreter: ${PY}"
echo "[i] address    : ${BASE}"
echo "[i] storyboard + page assembly work without SwarmUI;"
echo "    image generation needs SwarmUI running (see README)."
echo

exec "${PY}" -m backend.main "${PORT}"
