# la-plancheck — one-command developer workflow.
#   make dev    -> start Postgres/PostGIS + Redis (docker), install deps, run API (:8000) and web (:3000)
#   make seed   -> download LA GeoHub / LA County layers and load them into PostGIS
#   make test   -> run all Python + web tests
SHELL := /bin/bash
.DEFAULT_GOAL := help
export UV_SYSTEM_CERTS ?= 1

UV      ?= uv
PNPM    ?= pnpm
PY      := $(UV) run --project . python
API_DIR := apps/api
WEB_DIR := apps/web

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
infra: ## Start Postgres/PostGIS/pgvector + Redis in Docker and wait until healthy
	docker compose up -d --build db redis
	@echo "waiting for database..."; \
	for i in $$(seq 1 40); do docker compose exec -T db pg_isready -U lapc -d lapc >/dev/null 2>&1 && break; sleep 1; done
	$(PY) -m lapc_geo.schema

.PHONY: dev
dev: setup infra ## Start everything: infra + API with reload + Next.js dev server
	./scripts/dev.sh

.PHONY: dev-lite
dev-lite: setup ## Start API + web WITHOUT Docker, using the offline fixture data (no PostGIS needed)
	LAPC_DATA_MODE=fixtures ./scripts/dev.sh

.PHONY: api
api: ## Run only the FastAPI server (reload); honours API_PORT like scripts/dev.sh
	$(UV) run --project . uvicorn lapc_api.main:app --reload --port $${API_PORT:-8000}

.PHONY: web
web: ## Run only the Next.js dev server; honours WEB_PORT like scripts/dev.sh
	cd $(WEB_DIR) && $(PNPM) dev --port $${WEB_PORT:-3000}

.PHONY: seed
seed: ## Download GeoHub/County layers listed in packages/geo/lapc_geo/datasets.yaml and load into PostGIS
	$(PY) -m lapc_geo.schema
	$(PY) -m lapc_geo.load --all

.PHONY: record-fixtures
record-fixtures: ## Re-record the offline GeoJSON fixtures for the test addresses from the live services
	$(PY) -m lapc_geo.record_fixtures

.PHONY: test
test: test-py test-web ## Run all tests

.PHONY: test-py
test-py: ## Python unit + integration tests (fixture data mode)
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
clean: down ## Stop docker services and remove volumes (DELETES seeded data)
	docker compose down -v
