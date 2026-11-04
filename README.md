# la-plancheck

AI plan **pre-check** for Los Angeles construction permits.

Type a City of Los Angeles address (or APN) and get the parcel on a map, its zoning envelope
(height, setbacks, floor area, density, parking, ADU), every overlay and hazard flag (hillside, fire,
fault, liquefaction, HPOZ, specific plan, coastal, CPIO/ICO, SB 9) and a plain-English summary that
cites the Los Angeles Municipal Code (LAMC) section for every number.

The LLM extracts and explains; deterministic, versioned rules decide. Every figure in a report comes
from a YAML rule with an LAMC citation, not from a model.

> **Pre-check, not approval.** Zoning and hazard data come from public GIS layers and may be out of
> date or generalized. Final determinations are made by LADBS and Los Angeles City Planning (ZIMAS).
> This tool never approves, and nothing it produces is a permit, a clearance or a compliance finding.

Phase 1 (this repo today) is site feasibility. Phase 2 adds PDF plan pre-check for LA residential
zoning with sheet markups. See [docs/ROADMAP.md](docs/ROADMAP.md).

## Screenshots

Home page (fixture mode, the three example sites) and the report for 605 S Irving Blvd. The
report screenshot was taken where the basemap tiles were unreachable, so it shows the plain-background
fallback with the parcel polygon; with network access the parcel is drawn over the OpenFreeMap
Positron basemap.

![Home page](docs/images/home.png)

![Feasibility report for 605 S Irving Blvd](docs/images/report-getty-house.png)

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
<http://localhost:3000/datasets> lists the GIS layers the report reads. The API is on
<http://localhost:8000> (`/docs` for the OpenAPI UI).

`make dev` installs Python and web dependencies, starts Postgres/PostGIS/pgvector and Redis in
Docker, creates the `geo.*` schema, and runs the API (with reload) and the Next.js dev server on the
host. Ctrl-C stops both.

Until you run `make seed`, the database is empty and `LAPC_DATA_MODE=auto` falls back to the
offline fixture data, which **only knows three sample addresses**:

| address | zone | notable flags |
|---|---|---|
| 605 S Irving Blvd, Los Angeles, CA 90005 | `R1-1` | HPOZ (Windsor Square) |
| 2607 Glendower Ave, Los Angeles, CA 90027 | `R1-1` | hillside, very high fire hazard, historic resource |
| 2509 Ocean Front Walk, Los Angeles, CA 90291 | `RD1.5-1-O` | coastal zone, specific plan (Venice) |

Any other address is still sent to the live geocoder (Census, then Nominatim, per `LAPC_GEOCODER`):
when it resolves, the fixture store has no parcel for it and the API returns 404 `parcel_not_found`
(or `outside_city_of_la` for points outside the City); when the geocoder is unreachable, or with
`LAPC_GEOCODER=fixture`, it returns 404 `geocode_failed` instead. The fixture values were entered
from public knowledge of these landmark sites and are marked unverified until re-recorded from the
live services (see below); reports say so in `warnings`. Layers nobody checked at the three sites
(liquefaction, flood, transit...) report `unknown` and are listed under "Not evaluated".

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

Runs the API and web app against the fixture GeoJSON (`LAPC_DATA_MODE=fixtures`). No database, no
network beyond the geocoder, three sample addresses.

### Tests

```bash
make test        # Python tests + web typecheck/lint/vitest
make test-py     # pytest over apps/api, packages/rules, packages/geo in fixture mode
make test-web    # pnpm typecheck && pnpm lint && pnpm test
make lint        # ruff check + ruff format --check + eslint
make fmt         # ruff format + ruff check --fix
```

All tests pass offline. Tests marked `postgis` run only when `DATABASE_URL` is reachable (they are in
CI via a PostGIS service container); the one test marked `live` runs the real Claude Agent SDK
summary and needs `LAPC_LIVE=1` plus `ANTHROPIC_API_KEY` (a root `conftest.py` skips every
`live`-marked test otherwise). GeoHub / Census are exercised by `make record-fixtures`, not by tests.

## Repository layout

```
apps/web/            Next.js 15 + TypeScript + Tailwind + shadcn/ui + MapLibre GL   (pnpm)
apps/api/            FastAPI, python package lapc_api: routers, feasibility service, Claude summary agent
packages/rules/      lapc_rules: YAML rule packs (la_city/residential_zoning.yaml) + deterministic checks
packages/geo/        lapc_geo: dataset catalogue, ArcGIS loaders, PostGIS/GeoJSON stores, geocoders, fixtures
infra/db/            Postgres 16 + PostGIS 3.4 + pgvector image for docker compose
scripts/dev.sh       runs API + web together (used by make dev / make dev-lite)
docs/                ARCHITECTURE, ROADMAP, DATA_SOURCES, RULES_AUTHORING, dev/ contracts
```

Python is one uv workspace (root `pyproject.toml`, one `.venv`, one `uv.lock`); `uv run pytest`
runs every package's tests. Ruff config is at the root.

Useful one-offs:

```bash
uv run python -m lapc_rules envelope "R1-1" --lot-area 6000 --hillside   # envelope table for a zone
uv run python -m lapc_rules zone "[Q]R3-1-CDO"                           # how a zone string parses
uv run python -m lapc_rules validate packages/rules/la_city              # validate the rule packs
uv run python -m lapc_geo.catalog --list                                 # the dataset catalogue
curl -s localhost:8000/rules/R1-1?hillside=true | jq .                    # envelope via the API
curl -s localhost:8000/datasets | jq '.loaded'                            # layers the current store has
uv run python -m lapc_api.report "605 S Irving Blvd, Los Angeles, CA 90005" --data-mode fixtures  # report from the CLI
```

## Environment variables

Copy `.env.example` to `.env`; `make dev` loads it, and the API also reads `.env` from the directory
it is started in (the repo root under `make api` / `scripts/dev.sh`). All are optional.

| variable | default | meaning |
|---|---|---|
| `DATABASE_URL` | `postgresql://lapc:lapc@localhost:5432/lapc` | PostGIS (docker compose default) |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis; reserved for Phase 2 job queue |
| `LAPC_DATA_MODE` | `auto` | `auto` (PostGIS if seeded, else fixtures) / `postgis` / `fixtures` |
| `LAPC_FIXTURES_DIR` | `packages/geo/fixtures` | recorded GeoJSON; relative paths resolve from the repo root |
| `LAPC_GEOCODER` | `census` | `census` (falls back to `nominatim`) / `nominatim` / `fixture` |
| `LAPC_NOMINATIM_USER_AGENT` | `la-plancheck-dev` | identifying User-Agent required by the Nominatim policy; put a contact in it |
| `ANTHROPIC_API_KEY` | unset | enables the Claude summary; unset gives a template summary |
| `LAPC_SUMMARY_MODEL` | `claude-opus-5-5` | Claude Agent SDK model for the summary (`claude-sonnet-5-5` is cheaper) |
| `LAPC_RULES_DIR` | `packages/rules/la_city` | directory of YAML rule packs |
| `LAPC_CORS_ORIGINS` | `http://localhost:3000` | comma-separated browser origins allowed by the API; a web app served from another origin/port must be listed here or use the same-origin `/api` rewrite (`NEXT_PUBLIC_API_URL=/api`), otherwise the browser blocks the call and the UI shows "API unreachable" |
| `LAPC_LOG_LEVEL` | `INFO` | API log level |
| `API_INTERNAL_URL` | unset | where the Next.js server proxies `/api/*` (e.g. `http://api:8000` in docker compose) |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | API base for the web app; change it together with `API_PORT` |
| `NEXT_PUBLIC_MAP_STYLE` | `https://tiles.openfreemap.org/styles/positron` | MapLibre style URL (free, no key) |
| `API_PORT` / `WEB_PORT` | `8000` / `3000` | ports used by `scripts/dev.sh`, `make api` and `make web` |
| `LAPC_LIVE` | unset | `1` runs the `live`-marked test (the real Claude agent run; also needs `ANTHROPIC_API_KEY`) |

## The Claude summary

Set `ANTHROPIC_API_KEY` in `.env` and restart. The API then writes each report's summary with the
Claude Agent SDK (model `LAPC_SUMMARY_MODEL`), using three read-only tools over the report that has
already been computed (`lookup_parcel`, `get_zoning_rules`, `explain_rule`). The summary must cite an
LAMC section for every number and may not say "approved" or "compliant"; `summary.generated_by` is
`claude_agent_sdk` and `summary.citations` lists the sections used.

Without a key everything still works: `summary.generated_by` is `template` and the text is filled
deterministically from the same report. `GET /health` shows which backend is active
(`summary_backend`). Send `"include_summary": false` to skip the summary.

## Troubleshooting

* **Port already in use (3000, 8000, 5432, 6379).** Set `API_PORT` / `WEB_PORT` in `.env` for
  `scripts/dev.sh`, `make api` and `make web`. When you change `API_PORT`, also set
  `NEXT_PUBLIC_API_URL=http://localhost:<port>` (the web app and the `/api` rewrite default to
  :8000; `.env.example` pins it) and restart the web dev server; when you change `WEB_PORT`, add
  `http://localhost:<port>` to `LAPC_CORS_ORIGINS` so the API accepts the browser origin. For the
  database and Redis, stop whatever holds the port or edit the `ports:` mapping in
  `docker-compose.yml` (and `DATABASE_URL`).
* **`docker compose` fails / "Cannot connect to the Docker daemon".** Start Docker Desktop (or the
  daemon) and re-run `make dev`, or use `make dev-lite`, which needs no Docker.
* **`make infra` hangs on "waiting for database..."** The first run builds the PostGIS image; give it
  a minute. `docker compose logs db` shows the reason if it keeps failing. `make clean` removes the
  volume and starts fresh (deletes seeded data).
* **Every other address returns `parcel_not_found` (or `geocode_failed`).** You are in fixture mode
  (check `GET /health` -> `data_mode`): only the three sample parcels exist, and addresses outside
  them need the live geocoder. Either use one of the three sample addresses or run `make seed`.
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
* **Summary says `template` although a key is set.** The key is read from the API process
  environment; restart the API after editing `.env`.

## Documentation

* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) - system design, request flow, rules engine, data layer, agent, testing, security
* [docs/ROADMAP.md](docs/ROADMAP.md) - phases 1-6 and open questions
* [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) - every GIS layer, its publisher, terms and refresh policy
* [docs/RULES_AUTHORING.md](docs/RULES_AUTHORING.md) - how to add zones, rules and check functions
* [docs/dev/PHASE1_CONTRACTS.md](docs/dev/PHASE1_CONTRACTS.md) - internal interface contracts between packages
* [CONTRIBUTING.md](CONTRIBUTING.md) - conventions, how to add a rule or a dataset, the "never claim approval" rule

## Licence and attribution

Zoning text (LAMC) is public. Building code text (California Building Code / Title 24, ICC) is
copyrighted and is not reproduced here; building-code rules are a later phase gated on an ICC
licence. GIS layers are used under their publishers' terms (see `docs/DATA_SOURCES.md`); ZIMAS is
never scraped. This project is not affiliated with the City of Los Angeles, LADBS or Los Angeles City
Planning.
