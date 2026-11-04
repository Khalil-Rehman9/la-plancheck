#!/usr/bin/env bash
# Runs the API (uvicorn --reload) and the web dev server together; Ctrl-C stops both.
set -euo pipefail
cd "$(dirname "$0")/.."
export UV_SYSTEM_CERTS="${UV_SYSTEM_CERTS:-1}"

# Export KEY=value lines from .env without executing the file as shell: values such as
# `name (email)` are not valid bash, and `. ./.env` would also clobber variables the caller set
# (`make dev-lite` passes LAPC_DATA_MODE=fixtures). Variables already in the environment win;
# surrounding quotes are stripped. The API itself reads .env through pydantic-settings.
load_dotenv() {
  local line key value
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in ''|'#'*) continue ;; esac
    [[ "$line" =~ ^[A-Za-z_][A-Za-z0-9_]*= ]] || continue
    key="${line%%=*}"
    value="${line#*=}"
    value="${value#\"}"; value="${value%\"}"
    value="${value#\'}"; value="${value%\'}"
    if [ -z "${!key+x}" ]; then export "$key=$value"; fi
  done < "$1"
}
if [ -f .env ]; then load_dotenv .env; fi

API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-3000}"
# The browser must call the API on the port it actually listens on.
export NEXT_PUBLIC_API_URL="${NEXT_PUBLIC_API_URL:-http://localhost:${API_PORT}}"

uv run --project . uvicorn lapc_api.main:app --reload --port "$API_PORT" &
API_PID=$!
(cd apps/web && pnpm dev --port "$WEB_PORT") &
WEB_PID=$!

cleanup() { kill "$API_PID" "$WEB_PID" 2>/dev/null || true; }
trap cleanup INT TERM EXIT

echo
echo "  API        -> http://localhost:${API_PORT}/docs  (LAPC_DATA_MODE=${LAPC_DATA_MODE:-auto}, LAPC_JOBS_MODE=${LAPC_JOBS_MODE:-inline}, LAPC_APP_DB=${LAPC_APP_DB:-auto})"
echo "  Web        -> http://localhost:${WEB_PORT}  (NEXT_PUBLIC_API_URL=${NEXT_PUBLIC_API_URL})"
echo "  Plan check -> http://localhost:${WEB_PORT}/plancheck  (upload a PDF/DXF set; 'make synth' writes sample sets to benchmarks/synthetic)"
if [ "${LAPC_JOBS_MODE:-inline}" = "celery" ]; then
  echo "  Jobs run on Celery: start 'make worker' in another terminal (Redis at ${REDIS_URL:-redis://localhost:6379/0})."
fi
echo
wait
