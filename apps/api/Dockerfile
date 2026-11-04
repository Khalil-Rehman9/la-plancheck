# la-plancheck API image (FastAPI, python package `lapc_api`).
#
# Build context is the REPO ROOT (see docker-compose.yml: `context: .`,
# `dockerfile: apps/api/Dockerfile`) because the API is one member of the uv
# workspace defined in the root pyproject.toml and depends on the sibling
# workspace packages `lapc-rules` (packages/rules), `lapc-geo` (packages/geo),
# `lapc-extract` (packages/extract) and `lapc-corrections` (packages/corrections).
#
#   docker build -f apps/api/Dockerfile -t lapc-api .
#   docker run --rm -p 8000:8000 -e LAPC_DATA_MODE=fixtures lapc-api
#   # the Celery worker (Phase 2, LAPC_JOBS_MODE=celery) runs from the same image:
#   docker run --rm -e LAPC_JOBS_MODE=celery -e REDIS_URL=redis://redis:6379/0 lapc-api \
#       celery -A lapc_api.jobs.celery_app worker --loglevel=info
#
# Runtime paths that the rest of the stack relies on (WORKDIR is /app):
#   /app/packages/geo/fixtures   -> LAPC_FIXTURES_DIR (docker-compose sets it explicitly)
#   /app/packages/rules/la_city  -> LAPC_RULES_DIR default (resolved relative to the repo root)
#
# NOTE: this image could not be built in the authoring environment (no Docker daemon there);
# the instructions follow the uv "Docker integration" guide and the flags were checked against
# `uv sync --help` for uv 0.11.x. Build it locally with the command above before relying on it.

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # uv: copy (not hard-link) from the cache, pre-compile .pyc, keep the venv at /app/.venv
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    # same default the Makefile exports; harmless when no custom CA bundle is mounted
    UV_SYSTEM_CERTS=1

# Install uv. Pinned to the series the repo's uv.lock was produced with; bump deliberately.
RUN pip install "uv>=0.11,<0.12"

WORKDIR /app

# --- 1. Dependency layer -----------------------------------------------------------------------
# Copy only the manifests first so third-party dependencies are cached independently of source
# edits. `uv.lock*` tolerates a missing lock file; the RUN below falls back to an unlocked sync.
COPY pyproject.toml uv.lock* ./
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY packages/rules/pyproject.toml packages/rules/pyproject.toml
COPY packages/geo/pyproject.toml packages/geo/pyproject.toml
COPY packages/extract/pyproject.toml packages/extract/pyproject.toml
COPY packages/corrections/pyproject.toml packages/corrections/pyproject.toml

RUN --mount=type=cache,target=/root/.cache/uv \
    if [ -f uv.lock ]; then \
        uv sync --frozen --no-dev --no-install-workspace; \
    else \
        echo "WARNING: uv.lock missing, resolving dependencies without a lock" >&2; \
        uv sync --no-dev --no-install-workspace; \
    fi

# --- 2. Source layer ---------------------------------------------------------------------------
# The workspace packages themselves (rule packs, fixtures and code) and the API.
COPY packages/rules packages/rules
COPY packages/geo packages/geo
COPY packages/extract packages/extract
COPY packages/corrections packages/corrections
COPY apps/api apps/api

RUN --mount=type=cache,target=/root/.cache/uv \
    if [ -f uv.lock ]; then \
        uv sync --frozen --no-dev; \
    else \
        uv sync --no-dev; \
    fi

# --- 3. Runtime --------------------------------------------------------------------------------
# Drop root. The venv is already built, so nothing below needs write access to /app.
RUN groupadd --system lapc && useradd --system --gid lapc --no-create-home lapc \
 && chown -R lapc:lapc /app
USER lapc

ENV PATH="/app/.venv/bin:$PATH" \
    LAPC_FIXTURES_DIR=/app/packages/geo/fixtures \
    LAPC_RULES_DIR=/app/packages/rules/la_city

EXPOSE 8000

# `GET /health` is defined in the Phase 1 API contract; python:slim ships no curl.
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "lapc_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
