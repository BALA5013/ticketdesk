#!/usr/bin/env bash
# Run TicketDesk locally (bash / macOS / Linux / CI). Usage: ./scripts/run_local.sh [port]
set -euo pipefail
PORT="${1:-8000}"

if [ ! -x ".venv/bin/python" ] && [ ! -x ".venv/Scripts/python.exe" ]; then
  python -m venv .venv
  ./.venv/bin/python -m pip install -q -r requirements-dev.txt
fi
PY=".venv/bin/python"
[ -x "$PY" ] || PY=".venv/Scripts/python.exe"

[ -f .env ] || cp .env.example .env
"$PY" -m scripts.seed
exec "$PY" -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port "$PORT" --reload
