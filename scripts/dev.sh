#!/usr/bin/env bash
# Runs the API (uvicorn --reload) and the web dev server together; Ctrl-C stops both.
set -euo pipefail
cd "$(dirname "$0")/.."
export UV_SYSTEM_CERTS="${UV_SYSTEM_CERTS:-1}"
if [ -f .env ]; then set -a; . ./.env; set +a; fi

uv run --project . uvicorn lapc_api.main:app --reload --port "${API_PORT:-8000}" &
API_PID=$!
(cd apps/web && pnpm dev --port "${WEB_PORT:-3000}") &
WEB_PID=$!

cleanup() { kill "$API_PID" "$WEB_PID" 2>/dev/null || true; }
trap cleanup INT TERM EXIT

echo
echo "  API   -> http://localhost:${API_PORT:-8000}/docs"
echo "  Web   -> http://localhost:${WEB_PORT:-3000}"
echo
wait
