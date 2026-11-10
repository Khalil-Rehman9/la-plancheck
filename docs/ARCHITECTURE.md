# Architecture

la-plancheck is an AI plan **pre-check** for construction permits in the City of Los Angeles. It is
sold first to applicants (architects, ADU builders, permit expediters) and later to cities that have
no AI plan-review tool of their own. It never approves anything: it produces a report of findings
tied to code sections and, from Phase 2, to sheet references on the applicant's own drawings, and
the applicant or a licensed professional takes that report to LADBS / Los Angeles City Planning, who
make the determination.

This document describes the system as built in Phase 1 (site feasibility) and Phase 2 (PDF plan
pre-check for LA residential zoning) and the extension points for later phases. Developer-facing
interface contracts live in `docs/dev/PHASE1_CONTRACTS.md` and `docs/dev/PHASE2_CONTRACTS.md`; the
extraction pipeline and its benchmark in `docs/EXTRACTION.md`; the dataset catalogue in
`docs/DATA_SOURCES.md`; rule-pack authoring in `docs/RULES_AUTHORING.md`; the plan in
`docs/ROADMAP.md`; what could not be verified in the build environment in `docs/VERIFICATION.md`.

## 1. The one principle

**The LLM extracts and explains. Deterministic, versioned code decides.**

* Every number in a report (height limit, setback, floor-area ratio, parking count, ADU allowance,
  SB 9 eligibility, and every Phase 2 finding's limit) comes from a YAML rule in
  `packages/rules/la_city/` evaluated by Python. Each rule carries an LAMC (or California Government
  Code) citation, an explanation and a `review_status`.
* Claude is used in exactly two roles: writing the plain-English summary of a report that the rules
  engine has already computed (Phase 1 and Phase 2), and, optionally, reading drawing sheets to
  propose facts with confidences (Phase 2 vision backend, only when `ANTHROPIC_API_KEY` is set). It
  is never asked "is this compliant?". Its summary is constrained to the facts in the report, must
  cite a section for every numeric statement and must not use the words "approved" or "compliant"
  (`FORBIDDEN_WORDS` in `lapc_api.agent.prompts` applies to every generated text).
* A fact the pipeline cannot read with enough confidence is `needs_info`, never guessed; the check
  that reads it then reports `needs_info`, never a value.
* Rule packs are versioned by jurisdiction, code edition and effective date. That versioned corpus of
  machine-readable rules, maintained against the published code, is the product's moat; the models
  are interchangeable.

Two legal constraints shape the roadmap. Zoning text (the Los Angeles Municipal Code) is public, so
Phases 1 and 2 are zoning only. Building code text (California Building Code / Title 24, derived from
the ICC model codes) is copyrighted, so no CBC/CRC/ICC text is written into this repository and
building-code rules wait for an ICC Code Connect licence (Phase 3 is a licence-gated scaffold).
ePlanLA submission cannot be automated under its terms; a licensed professional submits. ZIMAS has
no API that permits automated access and is never scraped.

## 2. System overview

```
                       browser
                         |
   +---------------------v----------------------+     apps/web  (Next.js 15, TypeScript, Tailwind,
   |  Web app  :3000                            |     shadcn/ui, MapLibre GL, PDF.js)
   |  /            address form                 |
   |  /report      map + feasibility report     |
   |  /report/print  printable feasibility      |
   |  /plancheck   upload PDF/DXF + address     |
   |  /plancheck/{id}  job progress, sheet      |
   |               viewer + markups, findings,  |
   |               facts, commonly cited, PDF   |
   +---------------------+----------------------+
                         |  POST /feasibility   POST /plancheck/jobs   GET /plancheck/jobs/{id}[/report.json|/report.pdf|/sheets/{n}.png|/file]
                         |  GET /me  POST /billing/checkout  POST /billing/webhook   (same-origin /api/* rewrite -> NEXT_PUBLIC_API_URL)
   +---------------------v----------------------+
   |  API  :8000  (FastAPI)  apps/api `lapc_api` |     GET /health  GET /rules/{zone}  GET /datasets  GET /feasibility/report.pdf
   |  routers/ feasibility plancheck account     |
   |           billing                           |
   |  services/ feasibility plancheck proposal   |
   |            markups flags                    |
   |  jobs/   runner (inline | celery) pipeline  |----> Redis (LAPC_JOBS_MODE=celery) ----> worker  `celery -A lapc_api.jobs.celery_app`
   |  db/     AppDb postgres|sqlite, migrations  |                                            (same code, same storage, same app DB)
   |  storage/ local | s3                        |
   |  auth.py (none | clerk)  billing.py (off | stripe)  observability.py (sentry, langfuse no-op)
   |  pdf/    feasibility_pdf  plancheck_pdf     |
   |  agent/  summary writers (Claude Agent SDK, template fallback)
   +--+----------+----------+----------+---------+
      |          |          |          |
+-----v----+ +---v------+ +-v--------+ +--v-----------+      +-------------------------------+
| lapc_geo | | lapc_    | | lapc_    | | lapc_         |      | Claude (optional, key needed) |
| packages | | rules    | | extract  | | corrections   |      | Agent SDK summary writers     |
| /geo     | | packages | | packages | | packages/     |      | Messages API vision backend   |
| catalogue| | /rules   | | /extract | | corrections   |      | (page raster + sheet text)    |
| geocoders| | YAML     | | ingest   | | curated cited |      | template / deterministic      |
| stores   | | packs,   | | classify | | table,        |      | fallback without a key        |
+--+---+---+ | checks,  | | facts,   | | commonly_     |      +-------------------------------+
   |   |     | envelope,| | backends,| | cited, model  |
   |   |     | findings | | synth,   | +---------------+
   |   |     +----------+ | benchmark|
   |   |                  +----------+
   v   v
+-----------+   +-----------+   +-----------------------------+   +------------------------------+
| PostGIS   |   | GeoJSON   |   | App DB  (jobs, reports,     |   | Storage  LAPC_STORAGE_DIR     |
| geo.*     |   | fixtures  |   | accounts, credit_ledger,    |   | (local) or S3                 |
| (Docker)  |   | packages/ |   | usage_events)               |   | jobs/{id}/source.pdf|dxf      |
+-----------+   | geo/      |   | Postgres schema `app`       |   |          /sheets/{n}.png      |
                | fixtures/ |   | or SQLite data/app.sqlite3  |   |          /report.json|pdf     |
                +-----------+   +-----------------------------+   +------------------------------+

External (never scraped): LA GeoHub / LA County eGIS ArcGIS REST (make seed), US Census geocoder /
Nominatim (fallback), Anthropic API (optional), Clerk JWKS (auth clerk), Stripe (billing stripe),
Sentry / Langfuse (observability). ZIMAS and ePlanLA are never touched.
```

The same picture as a Mermaid flowchart:

```mermaid
flowchart LR
  B[Browser] --> W[apps/web<br/>Next.js :3000<br/>/ /report /report/print<br/>/plancheck /plancheck/id]
  W -->|POST /feasibility<br/>POST /plancheck/jobs<br/>GET /plancheck/jobs/id ...| A[apps/api<br/>FastAPI :8000]
  A --> G[lapc_geo<br/>catalogue · geocode · stores]
  A --> R[lapc_rules<br/>YAML packs · checks · envelope · run_checks]
  A --> E[lapc_extract<br/>ingest · classify · facts · rasters]
  A --> K[lapc_corrections<br/>commonly cited]
  A --> S[agent/<br/>summary writers<br/>template fallback]
  A -->|LAPC_JOBS_MODE=celery| Q[(Redis)]
  Q --> WK[worker<br/>celery -A lapc_api.jobs.celery_app]
  WK --> E
  WK --> R
  WK --> K
  A --> D[(App DB<br/>Postgres app.* or SQLite)]
  WK --> D
  A --> ST[(Storage<br/>LAPC_STORAGE_DIR or S3)]
  WK --> ST
  G --> P[(PostGIS geo.*)]
  G --> F[(GeoJSON fixtures)]
  G -.make seed / geocode.-> X[LA GeoHub · LA County eGIS<br/>Census · Nominatim]
  S -.ANTHROPIC_API_KEY.-> C[Anthropic API]
  E -.ANTHROPIC_API_KEY, vision.-> C
  A -.LAPC_AUTH_MODE=clerk.-> CL[Clerk JWKS]
  A -.LAPC_BILLING_MODE=stripe.-> SP[Stripe]
```

Postgres carries three schemas' worth of data: `geo.*` (GIS layers, Phase 1), `app.*` (Phase 2
application tables) and pgvector for the Phase 4 "ask the code" retrieval index. Redis is the Celery
broker and result backend in `celery` jobs mode; nothing reads it in `inline` mode.

## 3. Request flow: `POST /feasibility`

`lapc_api.services.feasibility` orchestrates one request end to end. Every step is synchronous and
deterministic except the last one.

```
{ "address": "605 S Irving Blvd, Los Angeles, CA 90005" }   or   { "apn": "5503-016-001" }
  [ + optional "proposal": {"project_type": "single_family", "facts": {"proposed_height_ft": 34.5, ...}} ]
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
   5b. findings    with a proposal: lapc_rules.run_checks(pack, parsed_zone, site, Proposal.from_simple(...))
        |          -> list[Finding]; without one, findings == [] and proposal == null (Phase 1 bytes unchanged)
   6. summary      lapc_api.agent.write_summary(report)      Claude Agent SDK, or template when no key
        |
  FeasibilityReport JSON (schema_version "1.1", kind "pre_check", disclaimer, input, location, parcel,
  zoning, flags, envelope, sb9, adu, proposal, findings, summary, data {mode, vintage}, warnings)
```

Errors are explicit: `404 {"detail": {"code": "parcel_not_found" | "geocode_failed" |
"outside_city_of_la", "message": ...}}` and `422` for invalid input. The response always contains
every key of the contract (nulls allowed) so the web app can render partial data without guessing.
`GET /rules/{zone_string}` runs step 5 alone for an arbitrary zone string (`?hillside=true&lot_area_sqft=...`),
which is how the rules engine is exercised without any GIS data. `GET /feasibility/report.pdf?address=|apn=`
builds the same report and streams the printable PDF. `GET /health` reports `data_mode`,
`rules_version`, `summary_backend`, `jobs_mode`, `app_db`, `storage`, `vision_backend`,
`auth_mode` and `billing_mode`; `GET /datasets` serves the catalogue. `include_summary: false`
leaves `summary` as `null`.

## 4. Rules engine (`packages/rules`, package `lapc_rules`)

### Design

* **Rule pack** = one YAML file per jurisdiction and code area, e.g.
  `la_city/residential_zoning.yaml` (`pack_id: la_city_residential_zoning`, `code: LAMC`,
  `version: "2025.1"`, `effective_date: 2025-01-01`). The pack declares the zones it knows
  (R1 and its variation zones, RS, RE9-RE40, RA, RD1.5-RD6, R2, R3), named zone groups, and rules.
* **Rule** = `id`, `applies_to` (`zones` plus optional conditions: `hillside_area`, `hcr`,
  `height_district`, `near_major_transit`), a `check` name, `params` (numbers and tables such as
  slope bands or per-height-district ratios), an `explanation`, a `Citation(code, section, title,
  url)` and a `review_status` of `verified` or `needs_verification`. Envelope rows, check results
  and findings refer back to the rule as `rule_id`. Pydantic validates the whole file on load;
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
  `(params, facts) -> CheckResult(status="pass"|"fail"|"not_applicable"|"needs_info", ...)`. Check
  names: `max_height`, `min_setback`, `max_rfa_ratio`, `max_rfa_hillside_slope_band`,
  `min_lot_area`, `max_density`, `max_lot_coverage`, `min_open_space`, `min_parking`,
  `adu_allowance`, `informational`. Phase 2 extended three of them without changing any Phase 1
  result: `adu_allowance` is `not_applicable` ("No ADU proposed on the drawings.") when the
  drawings show no ADU, `max_height` is `needs_info` asking for the datum when `height_datum` is
  `unknown`, and `min_parking` compares covered spaces when the rule requires covered parking.
* **Findings** (`findings.py`, Phase 2): the shared fact vocabulary `FACT_SPECS` / `FACT_KEYS`
  (label and unit per key, `kind` site or proposal), `CHECK_FACT_KEYS` (which facts each check
  reads, primary key first, `{yard}` resolved from the rule), `SheetRef`, `ProposalFact`,
  `Proposal` (`from_simple` for hand-entered values), `Finding` (`finding_id`, `rule_id`, `title`,
  `category`, `check`, `status`, `measured`, `limit`, `unit`, `message`, `explanation`, `citation`,
  `sheet_refs`, `fact_keys`, `review_status`, `severity`) and
  `run_checks(pack, parsed_zone, site, proposal) -> list[Finding]`: the applicable rules minus the
  `sb9` category (and `informational` unless asked), each run with `facts_for_checks` (site facts +
  the zone's height district + every `ok` proposal fact; `needs_info` facts are omitted so the check
  itself says `needs_info`; the Assessor lot area and the zone string's height district are never
  overridden by the drawings). `sheet_refs` is the deduplicated union of the sources of the facts
  the check read, so every finding points back at the sheets. The canonical sample
  `docs/dev/fixtures/plancheck_report.sample.json` is reproduced byte for byte by a test.
* **CLI**: `python -m lapc_rules envelope "R1-1" --lot-area 6000 --hillside`, `... zone "[Q]R3-1-CDO"`,
  `... check "R1-1" --lot-area 39005 --facts '{"proposed_height_ft": 34.5}'`,
  `... validate packages/rules/la_city`.

### Why decisions are deterministic

1. **Reproducibility.** The same address, the same drawings and the same pack version give the same
   findings, byte for byte. A customer (or a city reviewer in Phase 6) can re-run a report and get
   the same result.
2. **Auditability.** A finding is a rule id plus a citation plus the measured and limit values plus
   the sheet it was read from. When a number is wrong, the fix is a YAML edit with a version bump
   and a test, not a prompt tweak.
3. **Liability.** A pre-check that produces different answers on different days, or that cannot show
   its working, is worse than none. Hallucinated setbacks are the failure mode that would end the
   product; that is why a low-confidence fact is `needs_info` and never a value.
4. **Cost and latency.** Rule evaluation is microseconds and free. Claude is spent only where language
   or vision is the job: summarising, and reading sheets the text heuristics cannot.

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
(NAD83 / California zone 5, US survey feet) with pyproj, never in degrees. `docker compose` runs the stock
`postgis/postgis:16-3.5` image; `infra/db/Dockerfile`
builds the pgvector-enabled variant for Phase 4 (`make db-image`).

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

## 6. Summary agents (`apps/api/lapc_api/agent/`)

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
disclaimer. With a proposal, findings are listed as bullets inside "What you can build" (the three
headings stay). The word range is an instruction to the Claude writer only; the template fallback
uses the same headings and disclaimer but lists every applicable envelope row and flag, so it runs
longer on sites with several overlays. `summary.citations` lists the sections the text cites.

**Plan-check summary** (`agent/plancheck_summary.py`, Phase 2) follows the same pattern:
`ClaudeAgentPlanCheckSummaryWriter` with the in-process MCP server `lapc_plancheck` and the
read-only tools `list_findings(status)`, `get_finding(finding_id)`, `get_fact(key)`,
`list_sheets()`, `explain_rule(rule_id)`; `TemplatePlanCheckSummaryWriter` without a key; Claude
failures fall back to the template with a warning. Sections: `## What the drawings show`,
`## Findings`, `## Next steps`; every numeric statement cites its section; ends with
`PLANCHECK_DISCLAIMER`. The `ResultMessage.usage` and `total_cost_usd` are recorded in
`usage_events` (kind `summary`) and in `PlanCheckReport.usage`; vision usage from the extraction
backend is recorded as kind `vision`.

**Cost note.** One summary is a single short agentic run (a few thousand input tokens, a few hundred
output tokens, at most eight turns) on the default Opus-class model. `LAPC_SUMMARY_MODEL` can be set
to `claude-sonnet-5-5` for cheaper runs; the vision backend defaults to Sonnet
(`LAPC_VISION_MODEL`) and reads one raster per sheet. `include_summary: false` skips the agent
entirely; without a key no model is called at all. Pricing changes; check the current Anthropic
pricing page rather than this document (the `cost_usd` figures are list-price snapshots).

## 7. Plan-check pipeline (Phase 2)

### 7.1 Request flow: `POST /plancheck/jobs`

```
multipart/form-data: file (.pdf | .dxf), address | apn (exactly one), project_type?, include_summary? (default true)
        |
   0. gate       auth (401 unauthorized in clerk mode), size (413 upload_too_large above LAPC_UPLOAD_MAX_MB),
        |        format: extension AND sniffed header must agree (%PDF- / ezdxf "  0\nSECTION"), else 400
        |        unsupported_file_type (.dwg included); billing stripe: one credit consumed in the job-creation
        |        transaction (402 payment_required when none; refunded if the job fails)
   1. store      storage.put_file(jobs/{id}/source.pdf|dxf); app.jobs row (status queued); runner.submit(job_id)
        |        -> 202 {"job_id", "status": "queued", "links": {"self": "/plancheck/jobs/{id}"}}
   2. run        InlineRunner (ThreadPoolExecutor inside the API) or CeleryRunner (Redis -> worker) call the
        |        same lapc_api.jobs.pipeline; progress(step, pct, message) -> app.jobs; steps:
        |          ingest -> classify -> extract   lapc_extract.extract_drawing_set (docs/EXTRACTION.md)
        |          feasibility                     Phase 1 assemble_report with Proposal(source="extraction")
        |          checks                          findings == feasibility.findings (lapc_rules.run_checks);
        |                                          warnings: lot-area gap > 10 % drawings vs Assessor,
        |                                          "decided from site data only" per pass/fail finding without a sheet ref
        |          markups                         services/markups.build_markups (7.6)
        |          commonly cited                  lapc_corrections.commonly_cited(TriggerFlags ...) (7.8)
        |          summary                         plan-check summary writer (unless include_summary false)
        |          render                          sheet rasters at LAPC_RASTER_DPI + report.pdf -> storage
        |          done                            report.json -> storage + app.reports; usage rows
   3. poll       GET /plancheck/jobs/{id} -> JobStatus {status queued|running|done|failed, progress, input, error, report, links}
                 GET .../report.json  GET .../report.pdf  (409 job_not_done until done)
                 GET .../sheets/{n}.png?w=  (404 sheet_not_found)  GET .../file  GET /plancheck/jobs?limit=
```

Errors from `lapc_geo` keep their Phase 1 codes (`parcel_not_found`, `geocode_failed`,
`outside_city_of_la`); `lapc_extract` errors become `extraction_failed`; anything else
`internal_error`. They land on the job (`status: failed`, `error: {code, message}`), never as an
HTTP 500 to the poller. In `clerk` mode another user's job answers `403 job_forbidden`.

The `PlanCheckReport` (schema 2.0, `kind: pre_check`) is exactly the shape of
`docs/dev/fixtures/plancheck_report.sample.json`: `disclaimer` (`PLANCHECK_DISCLAIMER`), `input`,
`source {format, page_count, file_url, sha256}`, `feasibility` (the 1.1 report built with the
extracted proposal), `sheets[]`, `facts[]`, `findings[]`, `markups[]`, `commonly_cited[]`,
`summary`, `stats`, `extraction {backend, vision_model, confidence_thresholds, pipeline_version,
warnings}`, `usage`, `links`, `warnings`.

### 7.2 Jobs and runners (`lapc_api/jobs/`)

`JobRunner` is a protocol with `submit(job_id)`. `InlineRunner(ctx, max_workers=2)` runs the
pipeline in a `ThreadPoolExecutor` inside the API process (dev-lite, tests, the CLI);
`CeleryRunner` calls `run_plancheck_job.delay(job_id)`. `select_runner(settings, ctx)` picks by
`LAPC_JOBS_MODE` (`inline` default, `celery`).

Celery (`celery_app.py`): `Celery("lapc")` with broker and result backend `REDIS_URL`,
`task_acks_late=True`, `worker_prefetch_multiplier=1`, JSON serialisation;
`configure_celery(redis_url)` re-points it (tests use `redis://localhost:6379/1`). The task
(`tasks.py`, `lapc.plancheck.run`, `autoretry_for=(TransientJobError,)`, backoff, 3 retries) is
idempotent: a `done` job returns early, a `running` job with a heartbeat younger than 10 minutes
returns, otherwise it marks the row `running`, bumps `attempts` and runs; every progress callback
refreshes the heartbeat. The worker process builds its own `ReportContext` once
(`get_worker_context()`; `set_worker_context()` lets an in-process test worker share the
TestClient's SQLite file and storage directory). Entrypoint: `celery -A lapc_api.jobs.celery_app
worker --loglevel=info --concurrency=2` (`make worker`, the compose `worker` service). The API and
the worker must share the storage root and the application database.

`python -m lapc_api.plancheck <file> --address|--apn ... [--project-type] [--out]` runs the same
pipeline synchronously without HTTP (smoke tests, S3 checks).

### 7.3 Application database and migrations (`lapc_api/db/`)

`connect(settings) -> AppDb`: `LAPC_APP_DB=postgres` requires `DATABASE_URL`; `sqlite` uses
`LAPC_APP_SQLITE_PATH` (parent dir created); `auto` probes Postgres with a 2 s timeout and falls
back to SQLite (`settings.app_db_resolved` records the answer; `GET /health` shows it).

SQL is written **once**, with `?` placeholders and a `{{S}}` table prefix, and `AppDb` rewrites it
per dialect: `?` -> `%s` (Postgres), `{{S}}` -> `app.` (Postgres) or `app_` (SQLite), `{{SCHEMA}}`
-> the bare schema name, and in DDL `{{JSON}}` -> `JSONB` / `TEXT`, `{{TS}}` -> `TIMESTAMPTZ` /
`TEXT`, `{{AUTOINC}}` -> `GENERATED ALWAYS AS IDENTITY` / `AUTOINCREMENT`. Index names are never
schema-qualified (Postgres rejects `CREATE INDEX app.x`), so they carry a literal `app_` prefix.
JSON columns are written as `json.dumps` strings and normalised on read (Postgres returns dicts).
Connections are opened per operation (SQLite: `timeout=30`, `isolation_level=None`,
`check_same_thread=False`, WAL journal, 30 s busy timeout, explicit `BEGIN IMMEDIATE` in
`transaction()`; Postgres: `connect_timeout=2`, autocommit, explicit transactions), so the inline
runner's worker thread and the request thread never share a connection.

`python -m lapc_api.db migrate [--url ... | --sqlite path] [--schema app]` (`make migrate`)
applies `migrations/NNNN_*.sql` in order, records them in `{{S}}schema_migrations`, and is
idempotent; the API lifespan runs it at startup in both modes. `0001_app.sql` creates `accounts`
(user, email, auth mode, credits), `jobs` (status, progress, input JSON, error JSON, storage key,
sha256, heartbeat, attempts, credit_consumed), `reports` (the report JSON per job), `usage_events`
(model tokens and cost per job and kind) and `credit_ledger` (deltas with a unique
`stripe_event_id` for webhook idempotency). `repo.py` wraps them as `JobsRepo`, `AccountsRepo`
(`add_credits` returns `False` on a duplicate Stripe event, `consume_credit`, `refund_credit`) and
`UsageRepo`. The repo suite runs twice: SQLite in a temp dir, and (`postgis` marker) Postgres in a
scratch schema `app_test_<pid>` that is dropped afterwards.

### 7.4 Storage (`lapc_api/storage/`)

`StorageBackend` protocol: `put_bytes`, `put_file`, `get_bytes` (raises `StorageKeyError`),
`exists`, `delete_prefix`, `local_path`. `LocalStorage(root)` maps keys to files under
`LAPC_STORAGE_DIR` with atomic writes (tmp + rename); `S3Storage(bucket, prefix, region,
endpoint_url, client)` uses boto3 with an injectable client (tests use `botocore.stub.Stubber`; the
live path is unverified here). `get_storage(settings)` picks by `LAPC_STORAGE`. Keys:
`jobs/{job_id}/source.{pdf|dxf}`, `jobs/{job_id}/sheets/{n}.png` (plus `.w{width}.png` resize
cache), `jobs/{job_id}/report.json`, `jobs/{job_id}/report.pdf`. A failed job creation deletes the
`jobs/{job_id}/` prefix again.

### 7.5 Extraction (`packages/extract`)

Documented in full in `docs/EXTRACTION.md`: ingestion (PyMuPDF for PDF text spans and vector paths,
ezdxf for DXF mapped to a 1600 px `raster_px` space, `.dwg` rejected), title-block sheet
classification, one deterministic extractor per fact key with the pinned confidence formula and
per-fact thresholds (below threshold -> `needs_info`, never a guess), the optional
`ClaudeVisionBackend` (Anthropic Messages API, base64 PNG + sheet text, structured JSON output,
confidences capped at 0.9, per-sheet fallback to the deterministic result on any API failure with a
warning, no usage recorded for failed calls), `render_sheet_png`, the synthetic set generator and
the benchmark harness. `ExtractedFact` **is** `lapc_rules.ProposalFact`, so there is no
translation layer between extraction, checks, the API and the web app.

### 7.6 Markups, viewer and PDFs

`services/markups.build_markups(facts, findings, sheets) -> list[Markup]` is deterministic
(`m-001...`): first, for every finding that is not `not_applicable`, one `bbox` per source (with a
bbox) of the finding's **primary fact** (`lapc_rules.primary_fact_key(rule)`), coloured by status
(`fail #dc2626`, `pass #16a34a`, `needs_info #d97706`), labelled `"<fact label> <value or 'not
read'> <unit> - <message> (<citation>)"`; then, for every `ok` fact, the `"property line"` source
becomes a blue `polyline` and every other not-yet-drawn source a blue `bbox` `fact` markup.
Coordinates stay in the sheet's `coord_space` (`pdf_points` with origin top-left for PDF,
`raster_px` for DXF); the web viewer scales them (`lib/markups.ts` `toViewport`) and the PDF
renderer draws them over the raster.

The web viewer (`components/plancheck/SheetViewer.tsx`, client-only) renders PDF pages with PDF.js
into a canvas (DXF sets show the server raster) and draws the markups as an SVG overlay with
`data-markup` / `data-finding` / `data-status` / `data-highlighted` attributes; sheet tabs with kind
badges, a thumbnail strip (`thumbnail_url`), zoom 50-200 %, `?sheet=n&finding=f-003` deep links,
and the page with the most markups opens first. `FindingsPanel` (filter chips by status, measured
vs limit, message, citation chip, sheet-reference buttons that jump the viewer), `FactsPanel`
(value, confidence bar, method, sheet; `needs_info` rows marked "not guessed"),
`CommonlyCitedPanel` ("These are not findings."), `SummaryCard`, downloads, and the Phase 1
`ReportView` collapsed below. The disclaimer banner is at the top and bottom of every page.

PDFs (`lapc_api/pdf/`): reportlab `SimpleDocTemplate`, letter portrait, a two-pass numbered canvas
that draws the report's disclaimer (first sentence "Pre-check, not approval." in bold) and "page N
of M" in the footer of **every** page. `render_feasibility_pdf` (title, parcel/zoning table,
envelope table with citation column, flags, SB 9 / ADU, summary, warnings) serves
`GET /feasibility/report.pdf`; `render_plancheck_pdf` adds the findings table (status, rule,
measured vs limit, citation, sheet refs), the facts table (value, confidence, method, sheet), one
page per marked-up sheet with the raster and the markup rectangles drawn over it, the "Commonly
cited" list and the summary. Tests open the bytes with `pypdf` and assert the disclaimer on every
page. The web `/report/print` page is the print-optimised HTML twin of the feasibility PDF.

### 7.7 Auth, billing, observability

* **Auth** (`auth.py`): `get_current_user(request) -> CurrentUser(user_id, email, auth_mode)`.
  `LAPC_AUTH_MODE=none` makes every request user `anonymous`. `clerk` requires
  `Authorization: Bearer <Clerk session JWT>`: `ClerkVerifier` fetches the JWKS at `CLERK_JWKS_URL`
  once (cached, refreshed on an unknown `kid`), picks the key by `kid` and verifies RS256 with
  `CLERK_ISSUER` (and `CLERK_AUDIENCE` when set), requiring `exp`, `iat`, `sub`; any failure is
  `401 unauthorized`. Jobs belong to `user_id`; `GET /me` returns the user, modes and credits.
  Tests build an RSA key, a JWKS served by `httpx.MockTransport` and signed tokens (valid, expired,
  wrong issuer, unknown kid, missing header). The web app sends the token from
  `window.Clerk?.session?.getToken()` when the Clerk script is present (it is **not** installed
  here), else from `localStorage["lapc_dev_token"]`.
* **Billing** (`billing.py`): `LAPC_BILLING_MODE=off` makes jobs free. `stripe`: a job needs one
  available credit (`402 payment_required`); `POST /billing/checkout` creates a Stripe Checkout
  Session (`mode=payment`, `STRIPE_PRICE_ID`, `client_reference_id=user_id`, success and cancel
  URLs) and returns `{checkout_url, session_id}` (`404 billing_disabled` when off);
  `POST /billing/webhook` verifies `Stripe-Signature` with `STRIPE_WEBHOOK_SECRET` and, on
  `checkout.session.completed`, grants `LAPC_CREDITS_PER_CHECKOUT` credits once per event id
  (duplicates answer `{"received": true, "duplicate": true}`; bad signature `400
  invalid_signature`). The credit is consumed inside the job-creation transaction and refunded when
  the job fails. Tests sign webhooks locally; Stripe itself is unverified here.
* **Observability** (`observability.py`): `init_observability(settings)` calls `sentry_sdk.init`
  (`traces_sample_rate` 0.1, `send_default_pii=False`) only when `SENTRY_DSN` is set;
  `get_langfuse()` returns a client only when the three `LANGFUSE_*` keys are set **and** the
  optional `langfuse` package imports (`uv sync --extra observability`), else a `NullTracer` with
  the same `trace/span/end` methods. Both are no-ops in tests.

### 7.8 Corrections ("Commonly cited for projects like this", `packages/corrections`)

`lapc_corrections/data/corrections.yaml` is a curated table of 65 corrections commonly issued by
LADBS and City Planning for residential zoning items, each with `correction_id`, `topic`
(setbacks, height, floor_area, lot_coverage, parking, open_space, density, hillside, hpoz,
coastal, specific_plan, adu, sb9, general), plain-English `text`, an LAMC / Gov. Code `Citation`,
`project_types`, `triggered_by` flag names, `frequency`, `source: curated` and
`review_status: needs_verification` (written from knowledge of LADBS correction sheets; American
Legal Publishing was unreachable). The loader rejects building-code tokens, the forbidden words and
uncited rows. `commonly_cited(TriggerFlags, limit=12)` is deterministic: eligibility by project
type and any active trigger (overlays, ADU, multi-family, failed / needs_info finding categories),
ordered by frequency rank, then topic matching a failed / needs_info category, then id. The API
builds `TriggerFlags` from the site flags, the proposal and the findings and renders the rows
under "Commonly cited for projects like this"; **a correction is never a finding** and is never
mapped to one.

The training scaffold (`python -m lapc_corrections.training ingest | normalise | label | fit |
evaluate`) turns anonymised correction letters (`.txt` / `.pdf`, kept out of git) into a
co-occurrence model (`FrequencyModel`, pure python with Laplace smoothing; `SklearnModel` only when
scikit-learn is installed) whose predictions (`model_predictions`, `source: model`) are merged after
the curated rows when `LAPC_CORRECTIONS_MODEL` points at a saved model. The model only ranks ids
that exist in the curated table, so it can never show an uncited correction. Three synthetic sample
letters let the pipeline run in tests; its metric on them (precision@5 = 0.0 on one held-out
letter) proves only that the pipeline runs.

### 7.9 Benchmark

`make synth` generates the synthetic corpus (four project types, PDF + DXF twins, truth sidecars
with `expected_findings` computed from Phase 1 APIs, seeded perturbations); `make benchmark` runs
`lapc_extract.benchmark` and writes `benchmarks/reports/<date>.md` + `.json` with fact
precision/recall/F1 per key, needs_info rate, calibration, finding-status accuracy and sheet
accuracy. The numbers recorded in the build environment (deterministic backend, seed 7) are in
`docs/EXTRACTION.md` section 7; real anonymised LADBS sets go under `benchmarks/real/` and are
never committed.

## 8. Environments and configuration

All configuration is environment variables read by `lapc_api.settings.Settings`
(pydantic-settings) and honoured by `lapc_geo` / `lapc_extract`, plus the dev-tooling knobs
(`API_PORT`, `WEB_PORT`, `API_INTERNAL_URL`, `LAPC_LIVE`) read by `scripts/dev.sh`, `next.config.ts`
and the tests. The README configuration table documents each one; `.env.example` carries them all
grouped by concern (secrets blank, the rarely changed ones commented out), and `make dev` /
`make dev-lite` read `.env`. The Phase 2 variables are pinned in `docs/dev/PHASE2_CONTRACTS.md`
section 2. Mode strings are lowercased, blank keys count as unset, relative paths resolve from the
repo root.

| variable | values | behaviour |
|---|---|---|
| `LAPC_DATA_MODE` | `auto` (default) / `postgis` / `fixtures` | GIS store: PostGIS if reachable and `geo.zoning` has rows, else fixtures; `postgis` fails loudly if unseeded; `fixtures` is `make dev-lite`, `make test-py`, CI |
| `LAPC_JOBS_MODE` | `inline` (default) / `celery` | plan-check pipeline in a thread inside the API, or enqueued on `REDIS_URL` for `make worker` / the compose `worker` |
| `LAPC_APP_DB` | `auto` (default) / `postgres` / `sqlite` | application tables in Postgres schema `app` (`DATABASE_URL`) or SQLite (`LAPC_APP_SQLITE_PATH`); `auto` probes Postgres for 2 s |
| `LAPC_STORAGE` | `local` (default) / `s3` | `LAPC_STORAGE_DIR` on disk, or `LAPC_S3_BUCKET` / `LAPC_S3_PREFIX` / `LAPC_S3_REGION` / `LAPC_S3_ENDPOINT_URL` |
| `LAPC_VISION_BACKEND` | `auto` (default) / `deterministic` / `claude` | `auto` is `claude` when `ANTHROPIC_API_KEY` is set, else `deterministic`; `LAPC_VISION_MODEL` names the model; `LAPC_EXTRACT_THRESHOLDS` overrides thresholds; `LAPC_RASTER_DPI` sets raster resolution |
| `LAPC_AUTH_MODE` | `none` (default) / `clerk` | anonymous, or Clerk JWT verification (`CLERK_JWKS_URL`, `CLERK_ISSUER`, `CLERK_AUDIENCE`); the web mirrors it with `NEXT_PUBLIC_AUTH_MODE` |
| `LAPC_BILLING_MODE` | `off` (default) / `stripe` | free jobs, or one credit per job with Stripe Checkout and webhook (`STRIPE_*`, `LAPC_BILLING_*_URL`, `LAPC_CREDITS_PER_CHECKOUT`); the web mirrors it with `NEXT_PUBLIC_BILLING_MODE` |
| `ANTHROPIC_API_KEY`, `LAPC_SUMMARY_MODEL` | unset / `claude-opus-5-5` | Claude summary writers (template fallback without a key) |
| `LAPC_CORRECTIONS_MODEL` | unset | saved corrections model to merge after the curated table |
| `SENTRY_DSN`, `LANGFUSE_*` | unset | observability; no-ops when unset |
| `LAPC_PUBLIC_API_URL` | unset | absolute base for `links.*` / raster URLs in PDFs and JSON; root-relative otherwise |
| `LAPC_UPLOAD_MAX_MB` / `NEXT_PUBLIC_UPLOAD_MAX_MB` | `60` | server and client upload limits |

Three ways to run it:

* `make dev` - Postgres/PostGIS and Redis in Docker (`docker compose up -d db redis`,
  then `python -m lapc_geo.schema`), API with reload on :8000 and Next.js dev server on :3000 on the
  host (`scripts/dev.sh`, which prints the `/plancheck` URL). Add `make seed` to fill PostGIS; until
  then `auto` falls back to fixtures. Jobs run inline unless `.env` sets `LAPC_JOBS_MODE=celery`,
  in which case `make worker` runs them; the app DB is Postgres (`auto` finds it) and the API
  migrates `app.*` at startup.
* `make dev-lite` - the same two processes with `LAPC_DATA_MODE=fixtures LAPC_JOBS_MODE=inline
  LAPC_APP_DB=sqlite` exported by the Makefile, so no Docker, no Redis and no Postgres probe;
  uploads under `data/uploads/`, app DB at `data/app.sqlite3`.
* `docker compose --profile full up --build` - everything in containers: `db`, `redis`, `api`
  (`apps/api/Dockerfile` built from the repo root, `LAPC_JOBS_MODE=celery`, `LAPC_APP_DB=postgres`,
  `LAPC_STORAGE_DIR=/app/data/uploads`), `worker` (same image, `celery -A lapc_api.jobs.celery_app
  worker --concurrency=2`, same env), both mounting the named volume `lapc-uploads`, and `web`
  (`apps/web/Dockerfile` with the `NEXT_PUBLIC_*` build args). The images were **not** built in the
  authoring environment (no Docker daemon); the file was validated by loading it as YAML only.

The planned production shape is the same containers on AWS (Postgres with PostGIS and pgvector,
Redis, S3 for uploaded drawings, Celery workers), Clerk for authentication, Stripe for billing,
Sentry for errors and Langfuse for LLM traces. Phase 2 wires every one of them behind a mode switch
with an offline default; the live integrations are listed as unverified in `docs/VERIFICATION.md`.

## 9. Testing strategy

| layer | where | what | network / services |
|---|---|---|---|
| Rules unit | `packages/rules/tests` | pack-content tests assert every rule carries an LAMC / Gov. Code citation and a review status and that every zone builds an envelope with the contract keys; envelope tests pin the numbers per zone and condition; zone-string parsing table; SB 9 / ADU; each check function incl. the Phase 2 branches (ADU not_applicable, height datum needs_info, covered parking); `findings.py` (vocabulary, `CHECK_FACT_KEYS` covers every check, `facts_for_checks` precedence, `run_checks` reproduces the sample fixture byte for byte); the CLI incl. `check` | none |
| Geo unit | `packages/geo/tests` | catalogue validation, APN normalisation, EPSG:2229 areas, ArcGIS paging against a fake `FeatureSource`, geocoder parsing from recorded responses, `GeoJsonStore` | none |
| Extraction | `packages/extract/tests` | dimension parser (> 30 cases, rejections never guess), PDF and DXF ingestion on sets generated into `tmp_path`, sheet classification ladder, every fact extractor and the confidence / threshold / needs_info policy, backends (fake Anthropic client: request shape, JSON schema, clamping, per-sheet fallback and warning text), rasters, synth determinism (sidecar sha256 per seed), the benchmark harness, end to end | none (`live`-marked Claude test skipped) |
| Corrections | `packages/corrections/tests` | table schema and content rules (citation family, forbidden words, building-code token ban, unique ids, every topic), `commonly_cited` eligibility and ordering (the sample fixture's four rows), model predictions and merge, the training CLI end to end on the synthetic letters | none (sklearn test skipped when not installed) |
| API unit + fixture integration | `apps/api/tests` | `POST /feasibility` with and without a proposal (Phase 1 bytes unchanged), schemas incl. `PlanCheckReport.model_validate(sample)` round trip, the plan-check routes and error codes with a synthetic set uploaded through `TestClient` in inline mode, markups against the sample oracle, PDFs (disclaimer on every page via `pypdf`), storage (local, S3 via `Stubber`), auth (RSA JWKS over `MockTransport`), billing (monkeypatched Stripe, locally signed webhook), observability no-ops, summary writers with `claude_agent_sdk.query` monkeypatched, the CLI; the app-DB repo suite on SQLite | none; the conftest pins SQLite, local storage, inline jobs, auth none, billing off, deterministic vision, no keys |
| API jobs, Celery mode | marker `redis` | the app in `LAPC_JOBS_MODE=celery` with an in-process `celery.contrib.testing.worker.start_worker` against `redis://localhost:6379/1`; a synthetic set uploaded, polled to `done`, and the report compared (facts, findings, markups, stats) with the inline-mode report for the same file (as specified in `docs/dev/PHASE2_CONTRACTS.md` 6.2) | Redis at `REDIS_URL`; skips with a clear reason when `ping()` fails (CI provides `redis:7-alpine`) |
| App DB on Postgres | marker `postgis` | the same repo suite against Postgres in a scratch schema `app_test_<pid>` (dropped afterwards); migrations idempotent in both dialects | local database at `DATABASE_URL`; skipped when unreachable |
| PostGIS (GIS) | marker `postgis` | schema creation, loader upserts and sweeps, `PostgisStore` queries against a scratch schema | local database only; skipped when unreachable |
| Live | marker `live` | the Claude Agent SDK summaries and the Claude vision backend against the real Anthropic API | skipped by the root `conftest.py` unless `LAPC_LIVE=1`; also needs `ANTHROPIC_API_KEY` |
| Web unit | `apps/web/lib/__tests__` (vitest) | `markups` (bbox and polyline transforms in both coord spaces, rounding, degenerate sheet), `findings` (group / count / sort / filter), `polling` (delays, terminal states, timeout, hidden-tab pause), `plancheck` (the sample JSON type-checks, `summariseStats`), `api` (error mapping, URL builders), `zoning` | none |
| Web end to end | `apps/web/e2e/plancheck.e2e.mjs` (`make e2e`) | Playwright against the inline API and the dev server: upload a synthetic set with the Getty House address, wait for `done`, canvas has pixels, >= 3 markups on the first sheet, clicking a failed finding switches sheets and highlights its markup, disclaimer twice, `report.pdf` link; screenshots in `e2e/screenshots/` | local API + web; not run in CI |

`make test-py` runs `pytest -q` with `LAPC_DATA_MODE=fixtures` over all five packages (root
`pyproject.toml` sets `testpaths`); `make test-web` runs `pnpm typecheck`, `pnpm lint` and `pnpm test`
(vitest); `make test` runs both. The fixture expected values are themselves marked
`"verified": false` until `make record-fixtures` has been run against the live services, and the
report lists that as a warning. The synthetic drawing corpus is generated at test time, never
committed.

## 10. Continuous integration

`.github/workflows/ci.yml` runs on pushes to `main` and on pull requests:

* **Python**: `uv sync` (from `uv.lock`, which the integrator updates once with `uv lock` after new
  workspace members land), `ruff check .`, `ruff format --check .`, `pytest -q` with
  `LAPC_DATA_MODE=fixtures`, a `postgis/postgis:16-3.5` service container (so the `postgis`-marked
  GIS and app-DB tests run) and a `redis:7-alpine` service container with a `redis-cli ping` health
  check and `REDIS_URL=redis://localhost:6379/0` (so the `redis`-marked Celery test runs; it skips
  cleanly when Redis is absent). `live` tests stay skipped.
* **Web**: pnpm 10 (the `packageManager` pin in `apps/web/package.json`) on Node 22,
  `pnpm install --frozen-lockfile`, `typecheck`, `lint`, `test`, `build`. The browser end-to-end
  script is **not** run in CI; developers run `make e2e` locally.

Nothing in CI touches GeoHub, the Census geocoder, the Anthropic API, Stripe, Clerk or S3.

## 11. Security, privacy and terms

* **No scraping.** ZIMAS has no documented API and its terms do not permit automated access, so the
  product never touches it; it reads the same underlying GeoHub layers and tells users to confirm in
  ZIMAS. ePlanLA is never automated: no code path logs in, uploads or submits; correction letters
  used for the training scaffold are downloaded by hand with the applicant's consent.
* **Respect data terms.** Each catalogue entry records its licence and a `redistribution` class.
  `attribution` layers are shown with their publisher; `runtime_only` layers (LA County parcels) are
  queried at request time and never re-published in bulk. Nominatim's usage policy (rate limit,
  identifying User-Agent, no bulk geocoding) is enforced in code.
* **Copyright.** LAMC text is public. CBC/Title 24 and ICC text is not reproduced anywhere in this
  repository and no building-code rules ship before a licence is in place; the corrections loader
  rejects building-code tokens. No Archistar code, rule packs, UI or branding are copied.
* **Secrets.** `ANTHROPIC_API_KEY`, `DATABASE_URL`, `STRIPE_*`, `CLERK_*`, `SENTRY_DSN`,
  `LANGFUSE_*` and the S3 credentials come from the environment only (`.env` is gitignored; blanks
  count as unset). The API and worker containers run as a non-root user. The summary agents' tools
  are read-only and scoped to the current report; they have no file, shell or network tools.
* **Uploads are the customer's data.** A drawing set, its sheet rasters and its reports live under
  `jobs/{job_id}/` in the configured storage (`LAPC_STORAGE_DIR` on disk by default, or the S3
  bucket) and in the application database (`app.jobs`, `app.reports`), keyed to the `user_id`
  (`anonymous` in auth mode `none`; in `clerk` mode another user's job is `403 job_forbidden`).
  **Retention default: keep until deleted.** Nothing expires on its own and there is no
  `DELETE /plancheck/jobs/{id}` route yet; deletion is an operator action (`StorageBackend.
  delete_prefix("jobs/{id}/")` plus removing the `app.jobs` / `app.reports` rows), and `docker
  compose down -v` destroys the `lapc-uploads` volume. A retention policy per customer (and a
  self-service delete) is a product decision still to be taken; until then operators own the
  directory.
* **What reaches Anthropic.** With `ANTHROPIC_API_KEY` set: the summary writers send the computed
  report content (facts, findings, envelope, flags) and the vision backend sends, per sheet, the
  page raster (PNG) and that sheet's text layer. Nothing else from the job (no account data) and
  nothing at all without a key; `GET /health` and every report say which backend ran. Celery
  carries only the `job_id`; Redis holds no drawing data.
* **Personal data.** Phase 1 stores nothing per request. Phase 2 stores the job input (filename,
  address or APN, project type), the uploaded file and the reports as above, `accounts` (user id,
  email from the Clerk token in `clerk` mode, credits), `credit_ledger` (Stripe event ids, never
  card data: payment happens on Stripe Checkout) and `usage_events` (token counts per job). Sentry
  runs with `send_default_pii=False`. The address a user types reaches the geocoder (Census or
  Nominatim) and nothing else.
* **Honest output.** Every report is labelled `kind: "pre_check"` and carries the disclaimer in the
  JSON, in the footer of every PDF page and at the top and bottom of every web page. Fixture-mode
  results, unverified rules, lot-area gaps, findings decided from site data only and vision
  fallbacks are flagged in `warnings`; facts below their threshold are `needs_info`, never values.
  Copy in the product never claims approval or compliance (see `CONTRIBUTING.md`).

## 12. Extension points for Phase 3 and beyond

The Phase 1 and 2 shapes were chosen so later phases add modules rather than rewrite them.

* **More packs.** `LAPC_RULES_DIR` can hold several packs; `load_packs()` reads a directory. A second
  jurisdiction is a new YAML file and GIS catalogue entries, not new engine code (the multi-city
  engine of Phase 6). Building-code packs (Phase 3) reuse the same `Rule` / `Citation` / check
  registry and the same `FACT_SPECS` / `CHECK_FACT_KEYS` plumbing for findings and markups once the
  ICC licence exists; until then nothing building-code related is written.
* **More facts.** A new extracted fact is a `FactSpec`, a `CHECK_FACT_KEYS` entry, an extractor, a
  threshold, a synth row and a web label (`docs/EXTRACTION.md` section 5); it then flows through
  findings, markups, PDFs and the viewer without new plumbing.
* **More datasets.** A new overlay or hazard is a `datasets.yaml` entry with a `flag_key`, a fixture
  file and a loader run; the flag then appears in every report and can become a corrections trigger.
* **Agent tools.** The summary agents' MCP servers are the seed of the Phase 4 "ask the code" chat
  with citations (pgvector over the LAMC), the correction-response writer (a correction letter plus
  the report's findings and sheet refs in, an itemised draft out, signed by a professional) and the
  rule-authoring assistant (drafting YAML that a human verifies). The curated corrections table and
  the trained co-occurrence model feed the same writer.
* **3D and BIM (Phase 5).** The envelope items and the extracted facts are already numeric and keyed,
  which is what a three.js / That Open Engine massing view and the IfcOpenShell-based IFC checks need
  (IFC-derived facts enter `run_checks` as a `Proposal` with method `computed`). deck.gl layers sit
  on the existing MapLibre map.
* **Reviewer portal (Phase 6).** Reports are plain JSON with a schema version, findings carry sheet
  refs and markups, and jobs are stored per user, so a city-facing queue is a new front end over the
  same API and the same deterministic rules.
