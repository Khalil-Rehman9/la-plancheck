# la-plancheck

AI plan **pre-check** for Los Angeles construction permits.

**Site feasibility (Phase 1).** Type a City of Los Angeles address (or APN) and get the parcel on a
map, its zoning envelope (height, setbacks, floor area, density, parking, ADU), every overlay and
hazard flag (hillside, fire, fault, liquefaction, HPOZ, specific plan, coastal, CPIO/ICO, SB 9) and a
plain-English summary that cites the Los Angeles Municipal Code (LAMC) section for every number.

**Plan pre-check (Phase 2).** Upload a residential drawing set (PDF or DXF) with its address. The
pipeline reads the sheets, extracts the project facts (lot area, footprint, height and datum,
setbacks, floor area, parking, open space, units, ADU) with a confidence and a sheet reference for
each, runs the same deterministic zoning checks against them, and returns findings tied to LAMC
sections **and to the sheets**, drawn as markups in a PDF.js viewer and in a printable report.

The LLM extracts and explains; deterministic, versioned rules decide. Every figure in a report comes
from a YAML rule with an LAMC citation, not from a model; a fact the pipeline cannot read with
enough confidence is `needs_info`, never a guess.

> **Pre-check, not approval.** Facts extracted from drawings may be wrong or incomplete; zoning and
> hazard data come from public GIS layers and may be out of date or generalized. Final
> determinations are made by LADBS and Los Angeles City Planning (ZIMAS). This tool never approves,
> and nothing it produces is a permit, a clearance or a compliance finding.

Phases 1 and 2 are built (Phase 2's benchmark on real submitted sets is pending; see
[docs/ROADMAP.md](docs/ROADMAP.md) and [docs/VERIFICATION.md](docs/VERIFICATION.md)). Phase 3
(building code) is gated on an ICC licence: no CBC/CRC/ICC text is in this repository. ePlanLA
submission is never automated and ZIMAS is never scraped.

## Screenshots

Home page (fixture mode, the three example sites) and the feasibility report for 605 S Irving Blvd.
The report screenshot was taken where the basemap tiles were unreachable, so it shows the
plain-background fallback with the parcel polygon; with network access the parcel is drawn over the
OpenFreeMap Positron basemap.

![Home page](docs/images/home.png)

![Feasibility report for 605 S Irving Blvd](docs/images/report-getty-house.png)

Phase 2 pages (`/plancheck`, `/plancheck/[id]` with the sheet viewer and the print view),
captured against the inline API with the seed-7 synthetic set `single_family_01.pdf` for the
Getty House address (fixture mode, deterministic backend). The sheet view is the deep link
`?sheet=1&finding=f-004`; the highlighted red boxes are the side-yard dimension strings the
failing finding was decided from.

![Plan pre-check upload page](docs/images/phase2-plancheck-upload.png)

![Plan pre-check report with the cover sheet and findings](docs/images/phase2-plancheck-report.png)

![Site plan with the markups of the failing side-yard finding](docs/images/phase2-plancheck-sheet.png)

![Print view of the feasibility report](docs/images/phase2-report-print.png)

The browser end-to-end check (`make e2e`) also writes `upload.png`, `report.png` and `sheet.png`
to `apps/web/e2e/screenshots/` on every run; the copies in git are from the real-API run and are
overwritten locally each time (only commit them when they changed on purpose).

## Prerequisites

* [Docker](https://docs.docker.com/get-docker/) with `docker compose` (for PostGIS and Redis; not
  needed for `make dev-lite`)
* [uv](https://docs.astral.sh/uv/) (Python 3.12 is installed by uv if missing)
* Node 22 and [pnpm](https://pnpm.io/) 10 (`corepack enable` picks up the version pinned in
  `apps/web/package.json`)
* `make`

## Quickstart

```bash
git clone https://github.com/Khalil-Rehman9/la-plancheck.git && cd la-plancheck
cp .env.example .env
make dev
```

Open <http://localhost:3000> and type an address, or click one of the three example addresses.
<http://localhost:3000/plancheck> uploads a drawing set. <http://localhost:3000/datasets> lists the
GIS layers the report reads. The API is on <http://localhost:8000> (`/docs` for the OpenAPI UI).

`make dev` installs Python and web dependencies, starts Postgres/PostGIS and Redis in
Docker, creates the `geo.*` schema, and runs the API (with reload) and the Next.js dev server on the
host. Ctrl-C stops both. Jobs run inline inside the API process unless `.env` says
`LAPC_JOBS_MODE=celery`, in which case `make worker` runs them (see below).

Until you run `make seed`, the database is empty and `LAPC_DATA_MODE=auto` falls back to the
offline fixture data, which **only knows three sample addresses**:

| address | zone | notable flags |
|---|---|---|
| 605 S Irving Blvd, Los Angeles, CA 90005 | `R1-1` | HPOZ (Windsor Square) |
| 2607 Glendower Ave, Los Angeles, CA 90027 | `R1-1` | hillside, very high fire hazard, historic resource |
| 2509 Ocean Front Walk, Los Angeles, CA 90291 | `RD1.5-1-O` | coastal zone, specific plan (Venice) |

Any other address is still sent to the live geocoder (Census, then Nominatim, per `LAPC_GEOCODER`):
when it resolves, the fixture store has no parcel for it and the API returns 404 `parcel_not_found`
(or `outside_fixture_coverage` for points outside the hand-built fixture boundary, which says
nothing about the real City limits); when the geocoder is unreachable, or with
`LAPC_GEOCODER=fixture`, it returns 404 `geocode_failed` instead. The fixture values were entered
from public knowledge of these landmark sites and are marked unverified until re-recorded from the
live services (see below); reports say so in `warnings`. Layers nobody checked at the three sites
(liquefaction, flood, transit...) report `unknown` and are listed under "Not evaluated".

### Plan check: `make dev-lite`, `/plancheck`, a synthetic set

The quickest end-to-end run needs no Docker, no key and no network beyond the geocoder:

```bash
make dev-lite                     # API + web, fixture GIS data, inline jobs, SQLite app DB, local storage
make synth                        # writes sample drawing sets to benchmarks/synthetic/ (PDF + DXF twins + truth sidecars)
```

Open <http://localhost:3000/plancheck>, drop `benchmarks/synthetic/single_family_01.pdf` (or its
`.dxf` twin) on the page, enter `605 S Irving Blvd, Los Angeles, CA 90005`, pick the project type
and submit. The job page polls `GET /plancheck/jobs/{id}` through the steps (ingest, classify,
extract, feasibility, checks, markups, summary, render) and then shows the sheet viewer with the
markups, the findings (status, measured vs limit, citation, sheet references that jump the
viewer), the facts read from the drawings (`needs_info` rows are marked "not guessed"), the
"Commonly cited for projects like this" list (context, never findings), the summary and the
Phase 1 site report. "Download report.pdf" gives the printable report with "Pre-check, not
approval" on every page. Without `ANTHROPIC_API_KEY` extraction uses the deterministic text-layer
backend and the summary is a template; the report says so (`extraction.backend`,
`summary.generated_by`).

The same run without the browser:

```bash
uv run python -m lapc_api.plancheck benchmarks/synthetic/single_family_01.pdf \
    --address "605 S Irving Blvd, Los Angeles, CA 90005" --project-type single_family --out report.json
```

Only the three fixture addresses resolve in dev-lite; the synthetic sets use them.

### Jobs on Celery: `make worker`

```bash
make infra                        # Postgres + Redis in Docker (or any Redis at REDIS_URL)
LAPC_JOBS_MODE=celery make api    # the API enqueues jobs instead of running them inline
make worker                       # celery -A lapc_api.jobs.celery_app worker --concurrency=2
```

The API and the worker must share `LAPC_STORAGE_DIR` (or the same S3 bucket) and the same
application database (`LAPC_APP_DB=postgres` with `DATABASE_URL`, or the same SQLite file).
`docker compose --profile full up --build` runs db, redis, api, worker and web together with a
shared uploads volume (not built in the authoring environment; see
[docs/VERIFICATION.md](docs/VERIFICATION.md)).

### Real data: `make seed`

```bash
make seed
```

Downloads every non-optional layer in `packages/geo/lapc_geo/datasets.yaml` from LA GeoHub, LA County
eGIS and the State/FEMA services via their ArcGIS REST endpoints and loads them into PostGIS
(`geo.<key>` tables): City zoning, LA County Assessor parcels (clipped to the City), city boundary,
Hillside Area, Very High Fire Hazard Severity Zones, Alquist-Priolo and fault rupture study areas,
liquefaction and landslide zones, HPOZs, Historic-Cultural Monuments, specific plans, coastal zone,
CPIOs, ICOs, community plan areas, council districts, major transit stops and methane zones.
`oil_field` and `flood_zone` are optional (`python -m lapc_geo.load --all --include-optional`).

Parcels are the big one (County-wide layer, hundreds of thousands of features inside the City) and
take a while; loads are resumable, so re-running `make seed` continues where it stopped. Once
`geo.zoning` has rows, `auto` mode uses PostGIS and any City of LA address works. Licences and the
terms we honour for each layer are in [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md).

The service URLs in the catalogue could not be reached from the environment this repo was authored
in and are marked `service_url_verified: false`. Run
`uv run python -m lapc_geo.catalog --verify --discover` first on your machine; it checks each URL and
proposes corrections without rewriting the file. `make record-fixtures` re-records the offline
fixtures for the three sample sites from the live services and marks them verified.

### No Docker: `make dev-lite`

```bash
make dev-lite
```

Runs the API and web app against the fixture GeoJSON (`LAPC_DATA_MODE=fixtures`) with inline jobs
(`LAPC_JOBS_MODE=inline`) and the SQLite application database (`LAPC_APP_DB=sqlite`, so Postgres
is never probed). No database server, no Redis, no network beyond the geocoder, three sample
addresses; uploads go to `data/uploads/`.

### Tests

```bash
make test        # Python tests + web typecheck/lint/vitest
make test-py     # pytest over apps/api, packages/rules, packages/geo, packages/extract, packages/corrections (fixture mode)
make test-web    # pnpm typecheck && pnpm lint && pnpm test
make lint        # ruff check + ruff format --check + eslint
make fmt         # ruff format + ruff check --fix
make e2e         # browser end-to-end of /plancheck (Playwright; API and web must be running)
```

All tests pass offline. Tests marked `postgis` run only when `DATABASE_URL` is reachable (they are
in CI via a PostGIS service container); tests marked `redis` run only when Redis answers at
`REDIS_URL` (CI provides `redis:7-alpine`); tests marked `live` run the real Claude agent summary
and the Claude vision backend and need `LAPC_LIVE=1` plus `ANTHROPIC_API_KEY` (a root `conftest.py`
skips every `live`-marked test otherwise). GeoHub / Census are exercised by `make record-fixtures`,
not by tests. The browser end-to-end script is not run in CI.

### Benchmark

```bash
make synth       # python -m lapc_extract.synth --out benchmarks/synthetic --seed 7 --count-per-type 3 --dxf
make benchmark   # python -m lapc_extract.benchmark ... --out benchmarks/reports/<date>.md (backend from LAPC_VISION_BACKEND, default deterministic)
```

Fact precision/recall per key, needs_info rate, calibration, finding-status accuracy and sheet
classification accuracy against the generated truth sidecars; real anonymised LADBS sets go under
`benchmarks/real/` (never committed). Procedure, metric definitions and the numbers recorded in the
build environment are in [docs/EXTRACTION.md](docs/EXTRACTION.md).

## Repository layout

```
apps/web/              Next.js 15 + TypeScript + Tailwind + shadcn/ui + MapLibre GL + PDF.js   (pnpm)
apps/api/              FastAPI, python package lapc_api: feasibility + plancheck routers, jobs (inline / Celery),
                       app DB (Postgres / SQLite), storage (local / S3), auth, billing, PDFs, Claude summary agents
packages/rules/        lapc_rules: YAML rule packs (la_city/residential_zoning.yaml), deterministic checks, findings
packages/geo/          lapc_geo: dataset catalogue, ArcGIS loaders, PostGIS/GeoJSON stores, geocoders, fixtures
packages/extract/      lapc_extract: PDF/DXF ingestion, sheet classification, fact extraction, vision backends,
                       synthetic set generator, benchmark harness
packages/corrections/  lapc_corrections: curated cited corrections table, "commonly cited" selector, training scaffold
benchmarks/            README + gitignored synthetic/, real/, reports/
infra/db/              database init SQL for docker compose, plus an optional pgvector image (make db-image, Phase 4)
scripts/dev.sh         runs API + web together (used by make dev / make dev-lite)
docs/                  ARCHITECTURE, ROADMAP, EXTRACTION, VERIFICATION, DATA_SOURCES, RULES_AUTHORING, dev/ contracts
```

Python is one uv workspace (root `pyproject.toml`, one `.venv`, one `uv.lock`); `uv run pytest`
runs every package's tests. Ruff config is at the root.

Useful one-offs:

```bash
uv run python -m lapc_rules envelope "R1-1" --lot-area 6000 --hillside   # envelope table for a zone
uv run python -m lapc_rules check "R1-1" --lot-area 39005 --lot-width 150 --lot-depth 260 \
    --facts '{"proposed_height_ft": 34.5, "stories": 2, "front_setback_ft": 20}'   # findings for a proposal
uv run python -m lapc_rules zone "[Q]R3-1-CDO"                           # how a zone string parses
uv run python -m lapc_rules validate packages/rules/la_city              # validate the rule packs
uv run python -m lapc_geo.catalog --list                                 # the dataset catalogue
uv run python -m lapc_api.db migrate                                     # app-DB migrations (make migrate)
uv run python -m lapc_api.plancheck set.pdf --address "..." --out report.json   # plan check from the CLI
uv run python -m lapc_corrections.training --help                        # correction-letter training scaffold
curl -s localhost:8000/rules/R1-1?hillside=true | jq .                    # envelope via the API
curl -s localhost:8000/health | jq .                                      # data_mode, jobs_mode, app_db, storage, vision_backend ...
curl -s -F file=@benchmarks/synthetic/single_family_01.pdf -F "address=605 S Irving Blvd, Los Angeles, CA 90005" \
    localhost:8000/plancheck/jobs                                         # 202 {"job_id": ...}
uv run python -m lapc_api.report "605 S Irving Blvd, Los Angeles, CA 90005" --data-mode fixtures  # feasibility from the CLI
```

## Environment variables

Copy `.env.example` to `.env`; `make dev` loads it, and the API also reads `.env` from the directory
it is started in (the repo root under `make api` / `scripts/dev.sh`). All are optional; secrets are
blank in the example. The Phase 2 variables are pinned in `docs/dev/PHASE2_CONTRACTS.md` section 2.

| variable | default | meaning |
|---|---|---|
| `LAPC_DB_PORT` | `5433` | Host port of the Docker database (`docker-compose.yml`); 5433 so a Homebrew / Postgres.app server on 5432 never clashes |
| `DATABASE_URL` | `postgresql://lapc:lapc@localhost:5433/lapc` | PostGIS (`geo.*`) and, with `LAPC_APP_DB=postgres`/`auto`, the application tables (`app.*`); must use `LAPC_DB_PORT` |
| `LAPC_DATA_MODE` | `auto` | `auto` (PostGIS if seeded, else fixtures) / `postgis` / `fixtures` |
| `LAPC_FIXTURES_DIR` | `packages/geo/fixtures` | recorded GeoJSON; relative paths resolve from the repo root |
| `LAPC_GEOCODER` | `census` | `census` (falls back to `nominatim`) / `nominatim` / `fixture` |
| `LAPC_NOMINATIM_USER_AGENT` | `la-plancheck-dev` | identifying User-Agent required by the Nominatim policy; put a contact in it |
| `LAPC_JOBS_MODE` | `inline` | `inline`: the plan-check pipeline runs in a worker thread inside the API (dev-lite, tests); `celery`: enqueue on Redis, `make worker` runs it |
| `REDIS_URL` | `redis://localhost:6379/0` | Celery broker and result backend (celery mode only) |
| `LAPC_APP_DB` | `auto` | application tables (jobs, reports, accounts, credits, usage): `postgres` (requires `DATABASE_URL`) / `sqlite` (`LAPC_APP_SQLITE_PATH`) / `auto` (Postgres when reachable within 2 s, else SQLite) |
| `LAPC_APP_SQLITE_PATH` | `data/app.sqlite3` | SQLite fallback file (gitignored) |
| `LAPC_STORAGE` | `local` | `local` or `s3` for uploads, sheet rasters and rendered reports |
| `LAPC_STORAGE_DIR` | `data/uploads` | local storage root (gitignored); the compose `api` and `worker` share `/app/data/uploads` |
| `LAPC_S3_BUCKET`, `LAPC_S3_PREFIX`, `LAPC_S3_REGION`, `LAPC_S3_ENDPOINT_URL` | unset, `plancheck/`, `us-west-2`, unset | S3 storage (not exercised live here) |
| `LAPC_UPLOAD_MAX_MB` | `60` | upload size limit -> `413 upload_too_large` |
| `LAPC_VISION_BACKEND` | `auto` | `auto`: `claude` when `ANTHROPIC_API_KEY` is set, else `deterministic`; or force one |
| `LAPC_VISION_MODEL` | `claude-sonnet-5-5` | model for the Claude vision backend (Anthropic Messages API with image blocks) |
| `LAPC_EXTRACT_THRESHOLDS` | unset | JSON object overriding per-fact confidence thresholds, e.g. `{"default":0.6,"lot_area_sqft":0.7}` |
| `LAPC_RASTER_DPI` | `72` | DPI of the sheet rasters served by `GET /plancheck/jobs/{id}/sheets/{n}.png` |
| `ANTHROPIC_API_KEY` | unset | enables the Claude summary writers and (in `auto`) the vision backend; unset gives a template summary and deterministic extraction |
| `LAPC_SUMMARY_MODEL` | `claude-opus-5-5` | Claude Agent SDK model for the summaries (`claude-sonnet-5-5` is cheaper) |
| `LAPC_CORRECTIONS_MODEL` | unset | path to a saved `lapc_corrections` model JSON; unset -> curated table only |
| `LAPC_AUTH_MODE` | `none` | `none`: every request is user `anonymous`; `clerk`: `Authorization: Bearer <Clerk JWT>` verified against `CLERK_JWKS_URL` / `CLERK_ISSUER` (`CLERK_AUDIENCE` optional) |
| `LAPC_BILLING_MODE` | `off` | `off`: jobs are free; `stripe`: a job needs one credit (`402`), `POST /billing/checkout` + `POST /billing/webhook` with `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_ID`, `LAPC_BILLING_SUCCESS_URL`, `LAPC_BILLING_CANCEL_URL` |
| `LAPC_CREDITS_PER_CHECKOUT` | `1` | credits granted per completed checkout session |
| `SENTRY_DSN` | unset | `sentry_sdk.init` only when set |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` | unset | Langfuse client only when all set and the optional `langfuse` package is installed; else a no-op |
| `LAPC_PUBLIC_API_URL` | unset | absolute base for links in PDFs/JSON; unset -> root-relative paths that the web app prefixes with `NEXT_PUBLIC_API_URL` |
| `LAPC_RULES_DIR` | `packages/rules/la_city` | directory of YAML rule packs |
| `LAPC_CORS_ORIGINS` | `http://localhost:3000` | comma-separated browser origins allowed by the API; a web app served from another origin/port must be listed here or use the same-origin `/api` rewrite (`NEXT_PUBLIC_API_URL=/api`), otherwise the browser blocks the call and the UI shows "API unreachable" |
| `LAPC_LOG_LEVEL` | `INFO` | API log level |
| `API_INTERNAL_URL` | unset | where the Next.js server proxies `/api/*` (e.g. `http://api:8000` in docker compose) |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | API base for the web app; change it together with `API_PORT` |
| `NEXT_PUBLIC_MAP_STYLE` | `https://tiles.openfreemap.org/styles/positron` | MapLibre style URL (free, no key) |
| `NEXT_PUBLIC_AUTH_MODE` | `none` | web: `none` / `clerk` (account menu, bearer token); keep in step with `LAPC_AUTH_MODE` |
| `NEXT_PUBLIC_BILLING_MODE` | `off` | web: `off` / `stripe` (credits badge, "Buy credits"); keep in step with `LAPC_BILLING_MODE` |
| `NEXT_PUBLIC_UPLOAD_MAX_MB` | `60` | web: client-side upload size check; the API enforces `LAPC_UPLOAD_MAX_MB` |
| `API_PORT` / `WEB_PORT` | `8000` / `3000` | ports used by `scripts/dev.sh`, `make api` and `make web` |
| `LAPC_LIVE` | unset | `1` runs the `live`-marked tests (real Claude agent and vision runs; also need `ANTHROPIC_API_KEY`) |

## The Claude summary and the vision backend

Set `ANTHROPIC_API_KEY` in `.env` and restart. The API then writes each report's summary with the
Claude Agent SDK (model `LAPC_SUMMARY_MODEL`), using read-only tools over the report that has
already been computed (`lookup_parcel`, `get_zoning_rules`, `explain_rule`; for plan checks
`list_findings`, `get_finding`, `get_fact`, `list_sheets`, `explain_rule`). The summary must cite an
LAMC section for every number and may not say "approved" or "compliant"; `summary.generated_by` is
`claude_agent_sdk` and `summary.citations` lists the sections used. With a key, `LAPC_VISION_BACKEND=auto`
also lets the Claude vision backend (`LAPC_VISION_MODEL`) read sheets the text heuristics cannot; it
proposes facts with confidences, the deterministic rules still decide, and any API failure falls
back per sheet to the deterministic result with a warning in the report. What reaches Anthropic in
vision mode is the page raster and the sheet's text layer, nothing else from the job.

Without a key everything still works: `summary.generated_by` is `template`, extraction is
`deterministic`, and the text is filled from the same report. `GET /health` shows which backends are
active (`summary_backend`, `vision_backend`, plus `jobs_mode`, `app_db`, `storage`, `auth_mode`,
`billing_mode`). Send `"include_summary": false` to skip the summary.

## What is not verified here

The build environment could reach PyPI, npm and GitHub only. The Claude vision and summary
paths, Stripe, Clerk, S3, Sentry, Langfuse, the Docker images and the compose `full` profile, and
the benchmark on real LADBS sets are therefore tested with fakes, stubs and fixtures, not live.
[docs/VERIFICATION.md](docs/VERIFICATION.md) lists each item with the exact command to run on a
developer machine; the GIS catalogue URLs and the LAMC numbers in the rule pack and the corrections
table carry the same `needs_verification` status.

## Troubleshooting

* **Port already in use (3000, 8000, 5432, 6379).** Set `API_PORT` / `WEB_PORT` in `.env` for
  `scripts/dev.sh`, `make api` and `make web`. When you change `API_PORT`, also set
  `NEXT_PUBLIC_API_URL=http://localhost:<port>` (the web app and the `/api` rewrite default to
  :8000; `.env.example` pins it) and restart the web dev server; when you change `WEB_PORT`, add
  `http://localhost:<port>` to `LAPC_CORS_ORIGINS` so the API accepts the browser origin. For the
  database and Redis, stop whatever holds the port or edit the `ports:` mapping in
  `docker-compose.yml` (and `DATABASE_URL` / `REDIS_URL`).
* **`make seed` says `role "lapc" does not exist`.** `DATABASE_URL` points at a Postgres that is
  not the Docker one (a Homebrew or Postgres.app server on 5432, for example). The Docker
  database is published on `LAPC_DB_PORT` (5433 by default); make sure `DATABASE_URL` in `.env`
  uses that port. `make seed` starts the Docker database itself, so it no longer needs
  `make dev` to have run first.
* **`docker compose` fails / "Cannot connect to the Docker daemon".** Start Docker Desktop (or the
  daemon) and re-run `make dev`, or use `make dev-lite`, which needs no Docker.
* **`make infra` hangs on "waiting for database..."** The first run builds the PostGIS image; give it
  a minute. `docker compose logs db` shows the reason if it keeps failing. `make clean` removes the
  volumes and starts fresh (deletes seeded data and uploaded drawings).
* **Every other address returns `parcel_not_found` (or `geocode_failed`).** You are in fixture mode
  (check `GET /health` -> `data_mode`): only the three sample parcels exist, and addresses outside
  them need the live geocoder. Either use one of the three sample addresses or run `make seed`.
* **A plan-check job stays `queued`.** `LAPC_JOBS_MODE=celery` without a worker: run `make worker`
  (with the same `LAPC_STORAGE_DIR` and app DB), or set `LAPC_JOBS_MODE=inline`. `GET /health`
  shows `jobs_mode`.
* **`400 unsupported_file_type`.** Only `.pdf` and `.dxf` are accepted, and the extension must
  match the sniffed header. DWG must be converted to DXF first.
* **`413 upload_too_large`.** Raise `LAPC_UPLOAD_MAX_MB` (and `NEXT_PUBLIC_UPLOAD_MAX_MB`).
* **Many facts are `needs_info`.** The set has no text layer (scanned PDF: the report warns `page N
  has no text layer; scanned sets need the vision backend`), or the labels are not the ones the
  extractors know (`docs/EXTRACTION.md` section 2). Below the confidence threshold a fact is
  `needs_info` by design, never guessed; set `ANTHROPIC_API_KEY` to try the vision backend.
* **The app database went to SQLite although Postgres is up.** `LAPC_APP_DB=auto` probes
  `DATABASE_URL` with a 2 s timeout; `make dev-lite` forces `sqlite` on purpose. Set
  `LAPC_APP_DB=postgres` to require Postgres (`make migrate` applies the `app` schema; the API also
  migrates at startup).
* **"API unreachable" in the web app although `GET /health` works.** The browser blocked the call:
  the page's origin is not in `LAPC_CORS_ORIGINS` (default `http://localhost:3000`), or
  `NEXT_PUBLIC_API_URL` points at the wrong port. Add the origin, or set `NEXT_PUBLIC_API_URL=/api`
  to use the same-origin Next.js rewrite.
* **`geocode_failed`.** The Census geocoder or Nominatim is unreachable or rate-limited. Check
  network access; corporate proxies and some sandboxes block them. `LAPC_GEOCODER=fixture` works for
  the sample addresses only.
* **`make seed` errors with 4xx/timeouts.** GeoHub / ArcGIS Online / LA County servers are blocked
  on some networks, and the catalogue URLs are unverified. Run
  `uv run python -m lapc_geo.catalog --verify --discover` and fix `datasets.yaml` from its report.
* **Blank map.** The basemap tiles (`NEXT_PUBLIC_MAP_STYLE`) could not load; the parcel still
  renders on a plain background. Point the variable at any reachable MapLibre style JSON.
* **`LAPC_DATA_MODE=postgis` raises at startup.** The database is unreachable or `geo.zoning` is
  empty: `make infra && make seed`.
* **Summary says `template` / extraction says `deterministic` although a key is set.** The key is
  read from the API (and worker) process environment; restart them after editing `.env`.

## Documentation

* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) - system design, request flows, rules engine, extraction, jobs, storage, app DB, auth, billing, PDFs, viewer, testing, security
* [docs/EXTRACTION.md](docs/EXTRACTION.md) - the extraction pipeline, fact table, confidence policy, adding a fact type, benchmark procedure and recorded numbers
* [docs/VERIFICATION.md](docs/VERIFICATION.md) - what could not be verified in the build environment and the command to verify each item
* [docs/ROADMAP.md](docs/ROADMAP.md) - phases 1-6, status and open questions
* [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) - every GIS layer, its publisher, terms and refresh policy
* [docs/RULES_AUTHORING.md](docs/RULES_AUTHORING.md) - how to add zones, rules and check functions
* [benchmarks/README.md](benchmarks/README.md) - synthetic sets, metrics, adding real anonymised sets
* [docs/dev/PHASE1_CONTRACTS.md](docs/dev/PHASE1_CONTRACTS.md), [docs/dev/PHASE2_CONTRACTS.md](docs/dev/PHASE2_CONTRACTS.md) - internal interface contracts between packages
* [CONTRIBUTING.md](CONTRIBUTING.md) - conventions, how to add a rule, a dataset, a fact type or a correction, the "never claim approval" rule

## Licence and attribution

Zoning text (LAMC) is public. Building code text (California Building Code / Title 24, ICC) is
copyrighted and is not reproduced here; building-code rules are a later phase gated on an ICC
licence. GIS layers are used under their publishers' terms (see `docs/DATA_SOURCES.md`); ZIMAS is
never scraped and ePlanLA submission is never automated. Uploaded drawings are the customer's data
and stay in the configured storage until the job is deleted. This project is not affiliated with the
City of Los Angeles, LADBS or Los Angeles City Planning.
