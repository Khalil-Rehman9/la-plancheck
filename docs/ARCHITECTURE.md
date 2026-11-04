# Architecture

la-plancheck is an AI plan **pre-check** for construction permits in the City of Los Angeles. It is
sold first to applicants (architects, ADU builders, permit expediters) and later to cities that have
no AI plan-review tool of their own. It never approves anything: it produces a report of findings
tied to code sections (and, from Phase 2, to sheet references), and the applicant or a licensed
professional takes that report to LADBS / Los Angeles City Planning, who make the determination.

This document describes the system as built in Phase 1 (site feasibility) and the extension points
for later phases. Developer-facing interface contracts live in `docs/dev/PHASE1_CONTRACTS.md`;
the dataset catalogue in `docs/DATA_SOURCES.md`; rule-pack authoring in `docs/RULES_AUTHORING.md`;
the plan in `docs/ROADMAP.md`.

## 1. The one principle

**The LLM extracts and explains. Deterministic, versioned code decides.**

* Every number in a report (height limit, setback, floor-area ratio, parking count, ADU allowance,
  SB 9 eligibility) comes from a YAML rule in `packages/rules/la_city/` evaluated by Python. Each
  rule carries an LAMC (or California Government Code) citation, an explanation and a
  `review_status`.
* Claude is used in exactly two roles: writing the plain-English summary of a report that the rules
  engine has already computed (Phase 1), and extracting facts from drawings (Phase 2 onwards). It is
  never asked "is this compliant?". Its summary is constrained to the facts in the report, must cite
  a section for every numeric statement and must not use the words "approved" or "compliant".
* Rule packs are versioned by jurisdiction, code edition and effective date. That versioned corpus of
  machine-readable rules, maintained against the published code, is the product's moat; the models
  are interchangeable.

Two legal constraints shape the roadmap. Zoning text (the Los Angeles Municipal Code) is public, so
Phases 1 and 2 are zoning only. Building code text (California Building Code / Title 24, derived from
the ICC model codes) is copyrighted, so building-code rules wait for an ICC Code Connect licence
(Phase 3). ePlanLA submission cannot be automated under its terms; a licensed professional submits.

## 2. System overview

```
                  browser
                    |
      +-------------v-------------+        apps/web  (Next.js 15, TypeScript, Tailwind,
      |  Web app  :3000           |        shadcn/ui, MapLibre GL)
      |  /  address form          |
      |  /report  map + report    |
      +-------------+-------------+
                    |  POST /feasibility   (same-origin /api/* rewrite -> NEXT_PUBLIC_API_URL)
      +-------------v-------------+
      |  API  :8000  (FastAPI)    |        apps/api  python package `lapc_api`
      |  routers/feasibility.py   |        GET /health  GET /rules/{zone}  GET /datasets
      |  services/feasibility.py  |-----------------------------+
      |  agent/  (summary writer) |                             |
      +------+-------------+------+                             |
             |             |                                    |
   +---------v---+   +-----v----------+              +----------v-----------+
   | lapc_geo    |   | lapc_rules     |              | Claude Agent SDK     |
   | packages/geo|   | packages/rules |              | model: LAPC_SUMMARY_ |
   | catalogue,  |   | YAML packs +   |              | MODEL (claude-opus-  |
   | geocoders,  |   | Python checks, |              | 5-5); in-process MCP |
   | stores      |   | envelope, SB 9,|              | tools; template      |
   +---+-----+---+   | ADU            |              | fallback without key |
       |     |       +----------------+              +----------------------+
       |     |
       |     +------------------+
       v                        v
 +-----------+          +---------------+       +------------------------------+
 | PostGIS   |          | GeoJSON       |       | External (never scraped):    |
 | geo.*     |          | fixtures      |       | LA GeoHub / LA County eGIS   |
 | (Docker)  |          | packages/geo/ |       | ArcGIS REST  (make seed)     |
 +-----------+          | fixtures/     |       | US Census geocoder /         |
                        +---------------+       | Nominatim (fallback)         |
                                                +------------------------------+
```

The same picture as a Mermaid flowchart:

```mermaid
flowchart LR
  B[Browser] --> W[apps/web<br/>Next.js :3000]
  W -->|POST /feasibility| A[apps/api<br/>FastAPI :8000]
  A --> G[lapc_geo<br/>catalogue · geocode · stores]
  A --> R[lapc_rules<br/>YAML packs · checks · envelope]
  A --> S[agent/<br/>Claude Agent SDK summary<br/>template fallback]
  G --> P[(PostGIS geo.*)]
  G --> F[(GeoJSON fixtures)]
  G -.make seed / geocode.-> X[LA GeoHub · LA County eGIS<br/>Census · Nominatim]
  S -.ANTHROPIC_API_KEY.-> C[Anthropic API]
```

Redis is started by `docker compose` for the Celery workers that Phase 2 needs (PDF extraction
jobs); nothing in Phase 1 reads it. Postgres also carries pgvector for the Phase 4 "ask the code"
retrieval index.

## 3. Request flow: `POST /feasibility`

`lapc_api.services.feasibility` orchestrates one request end to end. Every step is synchronous and
deterministic except the last one.

```
{ "address": "605 S Irving Blvd, Los Angeles, CA 90005" }   or   { "apn": "5503-016-001" }
        |
   1. geocode      lapc_geo.get_geocoder(LAPC_GEOCODER)      address -> (lon, lat), matched address
        |          census (default) -> nominatim fallback -> fixture; skipped for APN input
   2. parcel       store.parcel_at_point(lon, lat) | store.parcel_by_apn(apn)
        |          Parcel: APN/AIN, situs, use, lot area (assessor, else geometry in EPSG:2229),
        |          GeoJSON polygon, centroid.  Outside the City boundary -> 404 outside_city_of_la
   3. zoning       store.zoning_for(parcel.geometry)         ZIMAS-style ZONE_CMPLT, e.g. "[Q]R1-1-HCR"
        |          several polygons -> sorted by area_fraction, slivers < 2 % dropped, split_zoning flag
        |          lapc_rules.parse_zone_string -> ParsedZone (class, family, height district, [Q]/[T], overlays)
   4. flags        store.overlays_for(parcel.geometry)       one flag per catalogue flag_key:
        |          hillside_area, hcr, vhfhsz, alquist_priolo, fault_rupture_study_area, liquefaction,
        |          landslide, hpoz, historic_resource, specific_plan, coastal_zone, cpio, ico,
        |          community_plan_area, council_district, major_transit_stop, methane_zone, ...
        |          status yes / no / unknown (dataset not loaded) + severity + explanation + citation
   5. envelope     lapc_rules.build_envelope(pack, parsed_zone, SiteFacts(...))
        |          SiteFacts is filled from steps 2-4 (lot area, hillside, HCR, hazards, HPOZ, coastal,
        |          transit...).  Also sb9_eligibility(...) and adu_allowances(...).  All deterministic.
   6. summary      lapc_api.agent.write_summary(report)      Claude Agent SDK, or template when no key
        |
  FeasibilityReport JSON (schema_version "1.0", kind "pre_check", disclaimer, input, location, parcel,
  zoning, flags, envelope, sb9, adu, summary, data {mode, vintage}, warnings)
```

Errors are explicit: `404 {"detail": {"code": "parcel_not_found" | "geocode_failed" |
"outside_city_of_la", "message": ...}}` and `422` for invalid input. The response always contains
every key of the contract (nulls allowed) so the web app can render partial data without guessing.
`GET /rules/{zone_string}` runs steps 5 alone for an arbitrary zone string (`?hillside=true&lot_area_sqft=...`),
which is how the rules engine is exercised without any GIS data. `GET /health` reports
`data_mode`, `rules_version` and `summary_backend`; `GET /datasets` serves the catalogue as
`{count, data_mode, loaded: [dataset keys present in the current store], datasets: [...]}`.
`include_summary: false` on the request leaves `summary` as `null`.

## 4. Rules engine (`packages/rules`, package `lapc_rules`)

### Design

* **Rule pack** = one YAML file per jurisdiction and code area, e.g.
  `la_city/residential_zoning.yaml` (`pack_id: la_city_residential_zoning`, `code: LAMC`,
  `version: "2025.1"`, `effective_date: 2025-01-01`). The pack declares the zones it knows
  (R1 and its variation zones, RS, RE9-RE40, RA, RD1.5-RD6, R2, R3), named zone groups, and rules.
* **Rule** = `id`, `applies_to` (`zones` plus optional conditions: `hillside_area`, `hcr`,
  `height_district`, `near_major_transit`), a `check` name, `params` (numbers and tables such as
  slope bands or per-height-district ratios), an `explanation`, a `Citation(code, section, title,
  url)` and a `review_status` of `verified` or `needs_verification`. Envelope rows and check results
  refer back to the rule as `rule_id`. Pydantic validates the whole file on load;
  a malformed pack fails fast, not at request time.
* **Zone parsing** (`zones.py`) turns a ZIMAS zone string into a `ParsedZone`: qualifiers
  (`[Q]`, `[T]`, `(T)(Q)`), zone class and family (`RE15` -> family `RE`, density suffix `15`),
  height district (`1`, `1L`, `1VL`, `1XL`, `2`...; `1D` sets `d_limitation`), and overlay suffixes
  (`HCR`, `O`, `CDO`, `RIO`, `HPOZ`, `SP`...). Unknown strings never raise; they parse with
  `is_residential=False` so the report can still say "no residential rules in this pack".
* **Envelope** (`envelope.py`): `applicable_rules(pack, parsed_zone, site)` selects rules, then
  `build_envelope` emits `EnvelopeItem`s with stable keys the API and web rely on
  (`max_height_ft`, `front_setback_ft`, `max_rfa_sqft`, `parking_spaces`, `adu_max_sqft`...). Each
  item carries its `rule_id`, citation, conditions, notes and review status, so every cell of the
  envelope table in the UI is traceable to a line of YAML and a section of the LAMC.
* **Checks** (`checks.py`, `registry.py`): `@register_check("max_height")` functions of the shape
  `(params, facts) -> CheckResult(status="pass"|"fail"|"not_applicable"|"needs_info", ...)`. In
  Phase 1 they are exercised by tests and by `run_check`; in Phase 2 the facts come from drawing
  extraction. Check names: `max_height`, `min_setback`, `max_rfa_ratio`,
  `max_rfa_hillside_slope_band`, `min_lot_area`, `max_density`, `max_lot_coverage`,
  `min_open_space`, `min_parking`, `adu_allowance`, `informational`.
* **CLI**: `python -m lapc_rules envelope "R1-1" --lot-area 6000 --hillside`, `... zone "[Q]R3-1-CDO"`,
  `... validate packages/rules/la_city`.

### Why decisions are deterministic

1. **Reproducibility.** The same address and the same pack version give the same envelope, byte for
   byte. A customer (or a city reviewer in Phase 6) can re-run a report and get the same findings.
2. **Auditability.** A finding is a rule id plus a citation plus the measured and limit values. When a
   number is wrong, the fix is a YAML edit with a version bump and a test, not a prompt tweak.
3. **Liability.** A pre-check that produces different answers on different days, or that cannot show
   its working, is worse than none. Hallucinated setbacks are the failure mode that would end the
   product.
4. **Cost and latency.** Rule evaluation is microseconds and free. Claude is spent only where language
   is the job: summarising and (later) reading drawings.

Versioning rules: a published pack version is never edited in place. Bump `version` and
`effective_date`, keep the previous file under `packages/rules/la_city/archive/`, and the report's
`envelope.rules_version` tells the reader which edition produced it. As of `2025.1` every rule is
`needs_verification` because the build environment could not reach the published LAMC text; the
review workflow is in `docs/RULES_AUTHORING.md`.

## 5. Data layer (`packages/geo`, package `lapc_geo`)

### Catalogue

`lapc_geo/datasets.yaml` lists every GIS layer the product reads: 22 entries (19 downloaded by
default; `hcr` is derived from the zoning layer rather than downloaded, and `oil_field` and
`flood_zone` are optional, loaded only with `--include-optional`). Each entry names the publisher, portal and ArcGIS REST
`service_url`, the fields used, its `role` (`zoning`, `parcels`, `overlay`, `hazard`, `boundary`),
the report `flag_key` it drives, licence text, a `redistribution` class (`ok`, `attribution`,
`runtime_only`) and a refresh cadence. `GET /datasets` serves it and `docs/DATA_SOURCES.md` is its
human-readable form. Every `service_url` is marked `service_url_verified: false` until
`python -m lapc_geo.catalog --verify` has been run from a machine that can reach GeoHub;
`--discover` searches the GeoHub Hub API with each entry's `search_terms` and proposes corrected URLs
without rewriting the file.

### Loaders

`python -m lapc_geo.load --all | --dataset <key>` (what `make seed` runs) pages each ArcGIS layer
with `resultOffset`, stages pages with `COPY` and merges them into PostGIS with
`ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(...), 4326))`. Loads are resumable per dataset
(`geo.load_progress`), parcels are requested with a City-wide envelope and then clipped to the City
boundary, and a completed load records `geo.dataset_vintage`, which the report surfaces as
`data.vintage`. `python -m lapc_geo.record_fixtures` (`make record-fixtures`) re-records the offline
fixtures for the test sites from the same live services.

### PostGIS schema `geo.*`

`python -m lapc_geo.schema` creates (idempotently) one table per loadable dataset:

```
geo.<key>            id serial, source_id text (AIN/APN for parcels, else OBJECTID or a hash),
                     attributes jsonb, geom geometry(Geometry, 4326) + GIST index, loaded_at
geo.dataset_vintage  dataset_key, loaded_at, feature_count, source_url
geo.load_progress    dataset_key, next_offset, source_url, started_at, updated_at
```

Geometries are stored in EPSG:4326. Lot area derived from geometry is computed in **EPSG:2229**
(NAD83 / California zone 5, US survey feet) with pyproj, never in degrees. `infra/db/Dockerfile`
builds Postgres 16 + PostGIS 3.4 + pgvector for `docker compose`.

### Stores and fixture mode

`ParcelStore` is a small protocol: `parcel_at_point`, `parcel_by_apn`, `zoning_for`,
`overlays_for`, `vintage`. Two implementations:

* `PostgisStore(database_url)`: spatial queries against `geo.*`.
* `GeoJsonStore(fixtures_dir)`: the recorded GeoJSON files in `packages/geo/fixtures/` indexed with a
  Shapely STRtree. Used by tests, CI and `make dev-lite`. It only knows the three test sites in
  `fixtures/sites.json` (Getty House, Ennis House, a Venice Ocean Front Walk lot) and their
  placeholder APNs.

`get_store(mode)` honours `LAPC_DATA_MODE`: `fixtures` always uses the GeoJSON store, `postgis`
requires a reachable database with rows in `geo.zoning` (and raises otherwise), and `auto` (the
default) uses PostGIS when it is reachable and seeded, else the fixtures. The report's `data.mode`
always says which one answered.

### Geocoders

`get_geocoder(LAPC_GEOCODER)`: `census` (US Census Bureau onelineaddress API, default, falls back to
`nominatim`), `nominatim` (OSM Nominatim with the 1 request/second policy enforced and an identifying
`LAPC_NOMINATIM_USER_AGENT`), `fixture` (`fixtures/geocodes.json`). APN input skips geocoding
entirely; APNs are normalised (`5077-019-003`, `5077019003`, `5077 019 003` are the same parcel).
Production should use a paid geocoder; see `docs/DATA_SOURCES.md`.

## 6. Summary agent (`apps/api/lapc_api/agent/`)

`write_summary(report, settings) -> SummarySection` picks a backend:

* **`ClaudeAgentSummaryWriter`** when `ANTHROPIC_API_KEY` is set. It uses the Claude Agent SDK
  (Python, `claude_agent_sdk`) with an in-process MCP server (`create_sdk_mcp_server(name="lapc")`)
  exposing three tools, all of which read data the API has already computed for this report; the
  agent makes **no new network calls** to GIS services:
  * `lookup_parcel(address_or_apn)` -> the `SiteLookup` JSON for this report;
  * `get_zoning_rules(zone_string, hillside)` -> envelope items with citations;
  * `explain_rule(rule_id)` -> a rule's explanation and citation.
  `query()` runs with `model=settings.summary_model` (`LAPC_SUMMARY_MODEL`, default
  `claude-opus-5-5`), `allowed_tools` restricted to the three `mcp__lapc__*` tools, built-in tools
  disabled, `permission_mode="bypassPermissions"` (the tools are read-only) and `max_turns=8`. The
  final `ResultMessage.result` is the summary text; the tools the agent actually called are recorded
  in `summary.tool_calls`.
* **`TemplateSummaryWriter`** otherwise: a deterministic markdown template filled from the report.
  The API works fully offline and without a key; the report says `summary.generated_by: "template"`
  and `summary.model: null`, and the web app renders it the same way.

The system prompt pins the voice: written for an architect or owner, 180-320 words, three short
sections (What you can build / Constraints and overlays / Next steps), every numeric statement cites
an LAMC section in parentheses, never "approved" or "compliant", and it ends with the one-line
disclaimer. The word range is an instruction to the Claude writer only; the template fallback uses
the same three headings and disclaimer but lists every applicable envelope row and flag, so it runs
longer on sites with several overlays. `summary.citations` lists the sections the text cites.

**Cost note.** One summary is a single short agentic run (a few thousand input tokens, a few hundred
output tokens, at most eight turns) on the default Opus-class model. `LAPC_SUMMARY_MODEL` can be set
to `claude-sonnet-5-5` for cheaper runs; the plan for later phases is Sonnet for extraction and
bulk steps, Opus for the final narrative. `include_summary: false` on the request skips the agent
entirely. Pricing changes; check the current Anthropic pricing page rather than this document.

## 7. Web app (`apps/web`)

Next.js 15 (app router), TypeScript strict, Tailwind, shadcn/ui components checked into
`components/ui`, MapLibre GL. Three pages:

* `/` - address form with the three example addresses (the fixture sites), so fixture mode has
  something to click.
* `/report?address=...` - MapLibre map (parcel polygon and centroid, style from
  `NEXT_PUBLIC_MAP_STYLE`, plain background when tiles cannot load), zoning card, envelope table,
  flags coloured by severity with their explanations, SB 9 and ADU cards, the summary rendered as
  markdown, the disclaimer banner at the top and the bottom, and "Download JSON". `/report?apn=...`
  takes an APN instead.
* `/datasets` - the catalogue from `GET /datasets` (publisher, licence, refresh, verified flag) and
  which layers the running store has loaded.

`lib/api.ts` holds TypeScript types that mirror the `FeasibilityReport` contract field for field;
the API base is `NEXT_PUBLIC_API_URL` and `next.config` rewrites `/api/:path*` to it so the browser
can also call same-origin. Pure helpers (zone string formatting, flag grouping) have vitest tests.
PDF.js (sheet viewer and markups), deck.gl and three.js / That Open Engine arrive with Phases 2 and 5.

## 8. Environments and configuration

All configuration is environment variables read by `lapc_api.settings.Settings`
(pydantic-settings) and honoured by `lapc_geo`, plus the dev-tooling knobs (`API_PORT`, `WEB_PORT`,
`API_INTERNAL_URL`, `LAPC_LIVE`) read by `scripts/dev.sh`, `next.config.ts` and the tests. The README
configuration table documents each one; `.env.example` carries them all (the rarely changed ones
commented out), and `make dev` / `make dev-lite` read `.env`.

| `LAPC_DATA_MODE` | behaviour | used by |
|---|---|---|
| `auto` (default) | PostGIS if reachable and `geo.zoning` has rows, else fixtures | `make dev`, the `api` container |
| `postgis` | PostGIS required; fails loudly if unseeded | production |
| `fixtures` | recorded GeoJSON only; three sample addresses | `make dev-lite`, `make test-py`, CI |

Three ways to run it:

* `make dev` - Postgres/PostGIS/pgvector and Redis in Docker (`docker compose up -d db redis`,
  then `python -m lapc_geo.schema`), API with reload on :8000 and Next.js dev server on :3000 on the
  host (`scripts/dev.sh`). Add `make seed` to fill PostGIS; until then `auto` falls back to fixtures.
* `make dev-lite` - the same two processes with `LAPC_DATA_MODE=fixtures`, no Docker.
* `docker compose --profile full up` - everything in containers; the API image is
  `apps/api/Dockerfile` built from the repo root (uv workspace), the web image from `apps/web`.

The planned production shape is the same containers on AWS (Postgres with PostGIS and pgvector,
Redis, S3 for uploaded drawings, Celery workers), Clerk for authentication, Stripe for billing,
Sentry for errors and Langfuse for LLM traces. None of these are wired in Phase 1.

## 9. Testing strategy

| layer | where | what | network |
|---|---|---|---|
| Rules unit | `packages/rules/tests` | pack-content tests assert every rule carries an LAMC / Gov. Code citation and a review status and that every zone builds an envelope with the contract keys; envelope tests pin the numbers per zone and condition (flat vs hillside R1, RD1.5 density, R3 open space, height districts, parking); zone-string parsing table; SB 9 / ADU; each check function; the CLI | none |
| Geo unit | `packages/geo/tests` | catalogue validation, APN normalisation, EPSG:2229 areas, ArcGIS paging against a fake `FeatureSource`, geocoder parsing from recorded responses, `GeoJsonStore` | none |
| Fixture integration | `packages/geo/tests`, `apps/api/tests` | the three sites in `fixtures/sites.json` resolve to their expected zone string and flags; `POST /feasibility` returns a contract-complete report; the summary agent with `claude_agent_sdk.query` monkeypatched | none |
| PostGIS | marker `postgis` | schema creation, loader upserts and sweeps, `PostgisStore` queries against a scratch schema | local database only; skipped when `DATABASE_URL` is unreachable |
| Live | marker `live` | the Claude Agent SDK summary against the real Anthropic API (the only `live` test today; GeoHub / Census re-recording is `make record-fixtures`, a script, whose tests run offline) | skipped by the root `conftest.py` unless `LAPC_LIVE=1`; also needs `ANTHROPIC_API_KEY` |

`make test-py` runs `pytest -q` with `LAPC_DATA_MODE=fixtures` over all three packages (root
`pyproject.toml` sets `testpaths`); `make test-web` runs `pnpm typecheck`, `pnpm lint` and `pnpm test`
(vitest); `make test` runs both. The fixture expected values are themselves marked
`"verified": false` until `make record-fixtures` has been run against the live services, and the
report lists that as a warning.

## 10. Continuous integration

`.github/workflows/ci.yml` runs on pushes to `main` and on pull requests:

* **Python**: `uv sync`, `ruff check .`, `ruff format --check .`, `pytest -q` with
  `LAPC_DATA_MODE=fixtures` and a `postgis/postgis:16-3.4` service container, so the `postgis`-marked
  tests run in CI while `live` tests stay skipped.
* **Web**: pnpm 10 (the `packageManager` pin in `apps/web/package.json`) on Node 22, `pnpm install --frozen-lockfile`, `typecheck`, `lint`, `test`, `build`.

Nothing in CI touches GeoHub, the Census geocoder or the Anthropic API.

## 11. Security, privacy and terms

* **No scraping.** ZIMAS has no documented API and its terms do not permit automated access, so the
  product never touches it; it reads the same underlying GeoHub layers and tells users to confirm in
  ZIMAS. ePlanLA is never automated.
* **Respect data terms.** Each catalogue entry records its licence and a `redistribution` class.
  `attribution` layers are shown with their publisher; `runtime_only` layers (LA County parcels) are
  queried at request time and never re-published in bulk. Nominatim's usage policy (rate limit,
  identifying User-Agent, no bulk geocoding) is enforced in code.
* **Copyright.** LAMC text is public. CBC/Title 24 and ICC text is not reproduced anywhere in this
  repository and no building-code rules ship before a licence is in place. No Archistar code, rule
  packs, UI or branding are copied.
* **Secrets.** `ANTHROPIC_API_KEY` and `DATABASE_URL` come from the environment only (`.env` is
  gitignored). The API container runs as a non-root user. The summary agent's tools are read-only and
  scoped to the current report; it has no file, shell or network tools.
* **Personal data.** Phase 1 stores nothing per request: no accounts, no uploaded drawings, no report
  history. The address a user types reaches the geocoder (Census or Nominatim) and nothing else.
  From Phase 2, uploaded drawings go to S3 under the customer's account and retention becomes a
  product decision that this document will record.
* **Honest output.** Every report is labelled `kind: "pre_check"` and carries the disclaimer twice in
  the UI. Fixture-mode results and unverified rules are flagged as such in `warnings`. Copy in the
  product never claims approval or compliance (see `CONTRIBUTING.md`).

## 12. Extension points for Phase 2 and beyond

The Phase 1 shapes were chosen so later phases add modules rather than rewrite them.

* **Proposal and checks (Phase 2).** `POST /feasibility` already accepts an optional `proposal`
  (null today). Phase 2 fills it from PDF extraction (PyMuPDF + Claude vision + OpenCV for sheet
  reading, ezdxf for DWG/DXF) and runs `run_check(rule, facts)` for every applicable rule, producing
  findings with sheet references and Bluebeam-style markups rendered in PDF.js. Extraction runs as
  Celery jobs on the Redis already in `docker compose`, with drawings in S3.
* **More packs.** `LAPC_RULES_DIR` can hold several packs; `load_packs()` reads a directory. A second
  jurisdiction is a new YAML file and GIS catalogue entries, not new engine code (the multi-city
  engine of Phase 6). Building-code packs (Phase 3) reuse the same `Rule` / `Citation` / check
  registry once the ICC licence exists.
* **More datasets.** A new overlay or hazard is a `datasets.yaml` entry with a `flag_key`, a fixture
  file and a loader run; the flag then appears in every report automatically.
* **Agent tools.** The summary agent's MCP server is the seed of the Phase 4 "ask the code" chat with
  citations (pgvector over the LAMC) and the rule-authoring assistant (drafting YAML that a human
  verifies). Correction-letter prediction and the correction-response writer are new agents over the
  same report and rules objects.
* **3D and BIM (Phase 5).** The envelope items are already numeric and keyed, which is what a three.js
  / That Open Engine massing view and the IfcOpenShell-based IFC checks need. deck.gl layers sit on
  the existing MapLibre map.
* **Reviewer portal (Phase 6).** Reports are plain JSON with a schema version, so a city-facing view
  is a new front end over the same API and the same deterministic rules.
