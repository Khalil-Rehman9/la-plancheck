# la-plancheck - one-command developer workflow.
#   make dev       -> start Postgres/PostGIS + Redis (docker), install deps, run API (:8000) and web (:3000)
#   make dev-lite  -> the same without Docker: fixture data, inline jobs, SQLite app DB, local storage
#   make seed      -> download LA GeoHub / LA County layers and load them into PostGIS
#   make worker    -> Celery worker for plan-check jobs (LAPC_JOBS_MODE=celery on the API too)
#   make synth / make benchmark -> synthetic drawing sets and the extraction benchmark
#   make test      -> run all Python + web tests
SHELL := /bin/bash
.DEFAULT_GOAL := help
export UV_SYSTEM_CERTS ?= 1

UV      ?= uv
PNPM    ?= pnpm
PY      := $(UV) run --project . python
API_DIR := apps/api
WEB_DIR := apps/web

# .env is included literally (KEY=value, no quotes) and every variable exported to the recipes.
-include .env
export

.PHONY: help
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

.PHONY: setup
setup: ## Install Python (uv) and web (pnpm) dependencies
	@test -f .env || cp .env.example .env
	$(UV) sync
	cd $(WEB_DIR) && ($(PNPM) install --frozen-lockfile || $(PNPM) install)

.PHONY: infra
infra: ## Start Postgres/PostGIS + Redis in Docker and wait until healthy
	docker compose up -d db redis
	@echo "waiting for database..."; \
	for i in $$(seq 1 40); do docker compose exec -T db pg_isready -U lapc -d lapc >/dev/null 2>&1 && break; sleep 1; done
	@docker compose exec -T db pg_isready -U lapc -d lapc >/dev/null 2>&1 || { echo "database did not become ready; see 'docker compose logs db'"; exit 1; }
	$(PY) -m lapc_geo.schema

.PHONY: db-image
db-image: ## Build the pgvector-enabled database image (needed from Phase 4); then set LAPC_DB_IMAGE=la-plancheck-db in .env
	docker build --platform linux/amd64 -t la-plancheck-db ./infra/db

.PHONY: dev
dev: setup infra ## Start everything: infra + API with reload + Next.js dev server (jobs inline unless .env says celery)
	./scripts/dev.sh

.PHONY: dev-lite
dev-lite: setup ## Start API + web WITHOUT Docker: fixture data, inline jobs, SQLite app DB (never probes Postgres)
	LAPC_DATA_MODE=fixtures LAPC_JOBS_MODE=inline LAPC_APP_DB=sqlite ./scripts/dev.sh

.PHONY: api
api: ## Run only the FastAPI server (reload); honours API_PORT like scripts/dev.sh
	$(UV) run --project . uvicorn lapc_api.main:app --reload --port $${API_PORT:-8000}

.PHONY: web
web: ## Run only the Next.js dev server; honours WEB_PORT like scripts/dev.sh
	cd $(WEB_DIR) && $(PNPM) dev --port $${WEB_PORT:-3000}

.PHONY: worker
worker: ## Run the Celery worker for plan-check jobs (needs Redis at REDIS_URL; start the API with LAPC_JOBS_MODE=celery)
	LAPC_JOBS_MODE=celery $(UV) run --project . celery -A lapc_api.jobs.celery_app worker --loglevel=info --concurrency=2

.PHONY: migrate
migrate: ## Apply the application-database migrations (LAPC_APP_DB / DATABASE_URL / LAPC_APP_SQLITE_PATH decide the target)
	$(PY) -m lapc_api.db migrate

.PHONY: synth
synth: ## Generate the synthetic drawing sets (PDF + DXF twins + truth sidecars) into benchmarks/synthetic
	$(PY) -m lapc_extract.synth --out benchmarks/synthetic --seed 7 --count-per-type 3 --dxf

.PHONY: benchmark
benchmark: ## Run the extraction benchmark on benchmarks/synthetic (backend from LAPC_VISION_BACKEND, default deterministic)
	mkdir -p benchmarks/reports
	$(PY) -m lapc_extract.benchmark --sets benchmarks/synthetic --backend $${LAPC_VISION_BACKEND:-deterministic} --out benchmarks/reports/$$(date +%F).md

.PHONY: e2e
e2e: ## Browser end-to-end check of /plancheck (Playwright); needs the API (:8000, inline mode) and web (:3000) running
	node apps/web/e2e/plancheck.e2e.mjs

.PHONY: seed
seed: infra ## Start the database, then download the GeoHub/County layers (datasets.yaml) and load them into PostGIS
	$(PY) -m lapc_geo.load --all

.PHONY: record-fixtures
record-fixtures: ## Re-record the offline GeoJSON fixtures for the test addresses from the live services
	$(PY) -m lapc_geo.record_fixtures

.PHONY: test
test: test-py test-web ## Run all tests

.PHONY: test-py
test-py: ## Python unit + integration tests (fixture data mode; postgis/redis-marked tests skip when the service is absent)
	LAPC_DATA_MODE=fixtures $(UV) run --project . pytest -q

.PHONY: test-web
test-web: ## Web typecheck + lint + unit tests
	cd $(WEB_DIR) && $(PNPM) typecheck && $(PNPM) lint && $(PNPM) test

.PHONY: lint
lint: ## Lint Python (ruff) and web (eslint)
	$(UV) run --project . ruff check .
	$(UV) run --project . ruff format --check .
	cd $(WEB_DIR) && $(PNPM) lint

.PHONY: fmt
fmt: ## Format Python
	$(UV) run --project . ruff format .
	$(UV) run --project . ruff check --fix .

.PHONY: down
down: ## Stop docker services
	docker compose down

.PHONY: clean
clean: down ## Stop docker services and remove volumes (DELETES seeded data and uploaded drawings)
	docker compose down -v
