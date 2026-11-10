# Phase 1 contracts (internal)

This file pins the interfaces between the Phase 1 packages so they can be built in parallel.
It is a developer document; product docs live in `docs/ARCHITECTURE.md`, `docs/DATA_SOURCES.md`,
`docs/RULES_AUTHORING.md`.

## Repo layout

```
apps/web/                 Next.js 15 (app router) + TypeScript + Tailwind + shadcn/ui + maplibre-gl
apps/api/                 FastAPI, python package `lapc_api`
  lapc_api/main.py        app factory, CORS, routers
  lapc_api/settings.py    pydantic-settings (env vars below)
  lapc_api/schemas.py     pydantic models for FeasibilityReport (the JSON contract below)
  lapc_api/services/feasibility.py   orchestrates geocode -> parcel -> zoning -> flags -> envelope -> summary
  lapc_api/routers/feasibility.py    POST /feasibility, GET /health, GET /rules/{zone}, GET /datasets
  lapc_api/agent/         Claude Agent SDK summary writer (tools: lookup_parcel, get_zoning_rules, explain_rule)
  tests/
packages/rules/           python package `lapc_rules` (YAML rule packs + check functions)
  la_city/residential_zoning.yaml
  lapc_rules/{models.py,loader.py,zones.py,checks.py,envelope.py,registry.py}
  tests/
packages/geo/             python package `lapc_geo` (dataset catalogue, loaders, stores, geocoders)
  lapc_geo/datasets.yaml
  lapc_geo/{models.py,catalog.py,arcgis.py,schema.py,load.py,record_fixtures.py,geocode.py}
  lapc_geo/stores/{base.py,geojson_store.py,postgis_store.py}
  fixtures/               recorded GeoJSON per dataset + geocodes.json (offline dev + tests)
  tests/
docs/
infra/db/                 Postgres+PostGIS+pgvector Dockerfile
```

Python tooling: one **uv workspace** at the repo root (`pyproject.toml`), one `.venv` at the root,
`uv run pytest` runs every package's tests. Ruff config is at the root. Do **not** run `uv sync`,
`uv add` or `uv pip install` from a sub-package while others are working: list any new dependency you
need in your report and in your package's `pyproject.toml`; the integrator will sync.

Already installed in `.venv`: fastapi, uvicorn, pydantic, pydantic-settings, httpx, shapely, pyproj,
psycopg[binary], pyyaml, tenacity, claude-agent-sdk, anthropic, pytest,
pytest-asyncio, ruff.

## Environment variables (read by `lapc_api.settings.Settings`, also honoured by `lapc_geo`)

| var | default | meaning |
|---|---|---|
| `DATABASE_URL` | `postgresql://lapc:lapc@localhost:5432/lapc` | PostGIS |
| `LAPC_DATA_MODE` | `auto` | `auto` / `postgis` / `fixtures` |
| `LAPC_FIXTURES_DIR` | `packages/geo/fixtures` (resolved relative to repo root) | GeoJSON fixtures |
| `LAPC_GEOCODER` | `census` | `census` (falls back to nominatim) / `nominatim` / `fixture` |
| `LAPC_NOMINATIM_USER_AGENT` | `la-plancheck-dev` | required by Nominatim policy |
| `ANTHROPIC_API_KEY` | unset | when unset -> template summary, `generated_by: "template"` |
| `LAPC_SUMMARY_MODEL` | `claude-opus-5-5` | Agent SDK model |
| `LAPC_RULES_DIR` | `packages/rules/la_city` | directory of rule packs |

## 1. `lapc_rules` public API

```python
from lapc_rules import (
    load_pack, default_pack,          # RulePack from YAML (validated with pydantic)
    parse_zone_string,                # "[Q]R1-1-HCR" -> ParsedZone
    applicable_rules, build_envelope, # Envelope for a site
    run_check, CheckResult,           # deterministic check of a proposal against one rule (Phase 2 hook)
    RulePack, Rule, Citation, ParsedZone, SiteFacts, Envelope, EnvelopeItem,
)
```

### ParsedZone

`parse_zone_string("[Q]R1-1-HCR")` →
```python
ParsedZone(raw="[Q]R1-1-HCR", zone_class="R1", zone_family="R1",  # family: R1 for R1, R1V1..; RE for RE9..RE40; RD for RD1.5..RD6
           height_district="1", height_district_raw="1",            # "1", "1L", "1VL", "1XL", "2", "3", "4"; "1D" -> "1" with d_limitation=True
           d_limitation=False, qualifiers=["Q"],                     # [Q], [T], (T)(Q) -> ["Q","T"]
           overlays=["HCR"],                                         # supplemental use districts / suffixes: HCR, O, S, G, K, CA, POD, CDO, MU, FH, SN, RFA, RPD, NSO, RIO, CPIO, HPOZ, SP...
           is_residential=True, density_suffix=None)                 # density_suffix e.g. "1.5" for RD1.5, "15" for RE15
```
Must handle: `R1-1`, `RS-1`, `RE15-1-H`, `RA-1`, `RD1.5-1`, `R2-1VL`, `R3-1-O`, `[Q]R3-1-CDO`, `(T)(Q)R4-2`, `R1-1-HCR`, `R1V2-1-RIO`, `RE40-1-H`, `R1-1D`, `R1F1-1`, `R1R3-1`, `R1H1-1`. Unknown strings must not raise: `zone_class` is set to the leading token and `is_residential=False` when not in the pack.

### SiteFacts (input to envelope)

```python
SiteFacts(lot_area_sqft: float | None, lot_width_ft: float | None = None, lot_depth_ft: float | None = None,
          hillside_area: bool = False,         # LAMC 12.03 "Hillside Area" -> Baseline Hillside Ordinance applies
          hcr: bool = False,                   # Hillside Construction Regulation district
          vhfhsz: bool = False, alquist_priolo: bool = False, liquefaction: bool = False,
          flood_zone: bool = False,            # FEMA SFHA / floodway -> SB 9 conditional (65913.4(a)(6)(G)-(H))
          hpoz: bool = False, historic_resource: bool = False, specific_plan: str | None = None,
          coastal_zone: bool = False, cpio: str | None = None, ico: str | None = None,
          near_major_transit: bool | None = None,   # within 1/2 mile; None = unknown
          average_slope_pct: float | None = None)   # for BHO slope-banded RFA; None -> report band table
```

### Envelope

`build_envelope(pack, parsed_zone, site) -> Envelope` with `Envelope.items: list[EnvelopeItem]` where

```python
EnvelopeItem(key: str,            # stable keys below
             label: str, value: float | int | str | None, unit: str | None,
             value_text: str,     # human text e.g. "33 ft (28 ft where roof slope < 25%)"
             rule_id: str, citation: Citation, conditions: str | None, notes: str | None,
             review_status: Literal["verified", "needs_verification"])
```
Keys the API/web rely on (emit when applicable; omit when the zone has no such rule):
`min_lot_area_sqft`, `min_lot_width_ft`, `max_density_units`, `lot_area_per_unit_sqft`,
`max_height_ft`, `max_stories`, `front_setback_ft`, `side_setback_ft`, `rear_setback_ft`,
`max_rfa_sqft` (residential floor area), `max_far`, `max_lot_coverage_pct`, `open_space_sqft`,
`parking_spaces`, `adu_max_sqft`, `adu_height_ft`, `adu_setback_ft`, `jadu_max_sqft`.

Informational keys (`value` is `null`, the text is in `value_text`; consumers bucket them as
"Informational"): `hcr_regulations` (when `hcr=true`), `ab2097_parking` (when
`near_major_transit=true`). Rules of category `sb9` never appear in the envelope: the SB 9 rule's
summary is exposed through `sb9.summary` in the report instead (section 3).

`Citation(code="LAMC", section="12.21.1 A.1", title="Height of Buildings or Structures", url="https://codelibrary.amlegal.com/codes/los_angeles/latest/lamc/0-0-0-129640")` — the `url` may point at the LAMC chapter root on American Legal when the exact anchor is unknown.

### Checks (Phase 2 hook, tested now)

```python
@register_check("max_height")
def check_max_height(params: dict, facts: dict) -> CheckResult
run_check(rule, facts) -> CheckResult(status="pass"|"fail"|"not_applicable"|"needs_info", rule_id, measured, limit, message)
```
Check names used in the YAML: `max_height`, `min_setback`, `max_rfa_ratio`, `max_rfa_hillside_slope_band`,
`min_lot_area`, `max_density`, `max_lot_coverage`, `min_open_space`, `min_parking`, `adu_allowance`, `informational`.

## 2. `lapc_geo` public API

```python
from lapc_geo import (
    load_catalog, Dataset,                 # datasets.yaml
    get_store, ParcelStore,                # store factory honouring LAPC_DATA_MODE
    get_geocoder, Geocoder, GeocodeResult,
    Parcel, ZoningHit, OverlayHit, SiteLookup, lookup_site,
)
```

* `Parcel(apn: str, ain: str | None, situs_address: str | None, use_type: str | None, use_description: str | None,
  lot_area_sqft: float, lot_area_source: Literal["assessor","geometry"], geometry: dict (GeoJSON Polygon/MultiPolygon, EPSG:4326),
  centroid: tuple[float, float], source_dataset: str, attributes: dict)`
  Lot area from geometry must be computed in **EPSG:2229** (NAD83 / California zone 5, US survey feet) via pyproj; expose `lot_width_ft`/`lot_depth_ft` as `None` unless derivable from the minimum rotated rectangle (then report both with `dimensions_source="min_rotated_rectangle"`).
* `ZoningHit(zone_string: str, zone_class: str, height_district: str | None, area_fraction: float, attributes: dict)` — `zone_string` is the full ZIMAS-style string (field `ZONE_CMPLT` on the City layer). A parcel may intersect several zoning polygons → sorted by `area_fraction` desc; slivers under 2 % are dropped.
* `OverlayHit(dataset_key: str, name: str | None, attributes: dict, area_fraction: float)`.
* `SiteLookup(parcel: Parcel, zoning: list[ZoningHit], overlays: list[OverlayHit], data_mode: str, data_vintage: dict[str, str | None])`
* `ParcelStore` protocol: `parcel_at_point(lon, lat) -> Parcel | None`, `parcel_by_apn(apn) -> Parcel | None`,
  `zoning_for(geometry) -> list[ZoningHit]`, `overlays_for(geometry) -> list[OverlayHit]`, `vintage() -> dict`.
  Implementations: `GeoJsonStore(fixtures_dir)` (Shapely STRtree, used for tests/offline) and `PostgisStore(database_url)`.
  `get_store(mode="auto")`: postgis if reachable and `geo.zoning` has rows, else fixtures.
* `lookup_site(address: str | None, apn: str | None, store, geocoder) -> SiteLookup` raises `ParcelNotFound`, `GeocodeFailed`, `OutsideCityOfLA`.
* APN normalisation: accept `5077-019-003`, `5077019003`, `5077 019 003` → canonical `5077-019-003`; AIN is the 10-digit form.

### datasets.yaml entry shape

```yaml
- key: zoning                       # table geo.zoning, fixture file fixtures/zoning.geojson
  title: Zoning (City of Los Angeles)
  publisher: Los Angeles City Planning via LA GeoHub
  portal_url: https://geohub.lacity.org/datasets/...
  service_url: https://.../FeatureServer/0     # ArcGIS REST layer; loader pages with resultOffset
  service_url_verified: false                  # true once `python -m lapc_geo.catalog --verify` succeeds
  search_terms: ["Zoning"]                     # used by `lapc_geo.catalog --discover` to self-heal URLs via GeoHub search API
  geometry: polygon
  fields: {zone_string: ZONE_CMPLT, zone_class: ZONE_CLASS, height_district: HEIGHT_DIST}
  role: zoning | parcels | overlay | hazard | boundary
  flag_key: hillside_area                      # for overlays/hazards: which report flag it drives
  license: "..."                               # exact licence/terms text or name
  redistribution: ok | attribution | runtime_only
  refresh: weekly | monthly | quarterly
  notes: ...
```

Flag keys (overlay/hazard datasets map to exactly one): `hillside_area`, `hcr`, `vhfhsz`, `alquist_priolo`,
`fault_rupture_study_area`, `liquefaction`, `landslide`, `hpoz`, `historic_resource`, `specific_plan`, `coastal_zone`,
`cpio`, `ico`, `community_plan_area`, `council_district`, `major_transit_stop`, `city_boundary`, `flood_zone`,
`methane_zone`, `oil_field`, `rent_stabilization` (optional extras are welcome if a public layer exists).

### Fixtures and the three test sites

`fixtures/sites.json` lists the test sites with the **expected** values used by the integration test:

| id | address | expected zone_string | expected flags (yes) |
|---|---|---|---|
| getty_house | 605 S Irving Blvd, Los Angeles, CA 90005 | `R1-1` | hpoz (Windsor Square) |
| ennis_house | 2607 Glendower Ave, Los Angeles, CA 90027 | `R1-1` | hillside_area, vhfhsz, historic_resource (HCM #149) |
| venice_ofw | 2509 Ocean Front Walk, Los Angeles, CA 90291 | `RD1.5-1-O` | coastal_zone, specific_plan (Venice Coastal Zone) |

These expected values were entered from public knowledge of the three landmark properties and
are marked `"verified": false` until `make record-fixtures` re-records them from the live services
(this container cannot reach GeoHub). The fixture GeoJSON must be consistent with the expected values.
Fixture geometries may be approximate rectangles around the real parcel footprint; `geocodes.json`
maps each address to the lon/lat used by `FixtureGeocoder`.

## 3. API contract — `POST /feasibility`

Request:
```json
{ "address": "605 S Irving Blvd, Los Angeles, CA 90005" }      // or { "apn": "5503-016-001" }
// optional: "include_summary": true (default true), "proposal": null (Phase 2)
```
Errors: 404 `{ "detail": {"code": "parcel_not_found" | "geocode_failed" | "outside_city_of_la" | "outside_fixture_coverage", "message": "..."} }`, 422 for validation.

Response `FeasibilityReport` (all keys always present; nulls allowed):
```jsonc
{
  "report_id": "uuid", "generated_at": "iso8601", "schema_version": "1.0",
  "kind": "pre_check",
  "disclaimer": "Pre-check, not approval. Zoning and hazard data come from public GIS layers and may be out of date or generalized. Verify with LADBS and Los Angeles City Planning (ZIMAS) before relying on this report.",
  "input": { "address": "...", "apn": null },
  "location": { "matched_address": "...", "lon": -118.3, "lat": 34.06, "geocoder": "census|nominatim|fixture|apn" },
  "parcel": { "apn": "...", "ain": "...", "situs_address": "...", "use_type": "...", "use_description": "...",
              "lot_area_sqft": 7500.0, "lot_area_source": "assessor|geometry", "lot_width_ft": null, "lot_depth_ft": null,
              "dimensions_source": "min_rotated_rectangle" | null,   // width/depth are approximations from the parcel outline
              "geometry": { GeoJSON }, "centroid": [lon, lat] },
  "zoning": { "zone_string": "R1-1", "zone_class": "R1", "zone_family": "R1", "height_district": "1", "qualifiers": [],
              "overlays": [], "split_zoning": false,
              "zones": [ { "zone_string": "R1-1", "area_fraction": 1.0 } ],
              "zone_description": "R1 One-Family Zone (LAMC 12.08)", "is_residential": true },
  "flags": [ { "key": "hillside_area", "label": "Hillside Area (Baseline Hillside Ordinance)", "status": "yes|no|unknown",
               "severity": "info|caution|blocker", "explanation": "plain English, 1-3 sentences",
               "impact": "what it changes for the project", "source_dataset": "hillside_area", "attributes": {}, "citation": {...} | null } ],
  "envelope": { "zone_class": "R1", "rules_pack": "la_city_residential_zoning", "rules_version": "2025.1",
                "effective_date": "2025-01-01", "items": [ EnvelopeItem... ] },
  "sb9": { "eligibility": "likely|conditional|unlikely|not_applicable", "reasons": ["..."], "citation": {...},
           "summary": "what SB 9 allows (rule pack text)" | null },
  "adu": { "allowed": true, "items": [ EnvelopeItem... ], "notes": ["..."], "citation": {...} },
  "summary": { "text": "markdown", "generated_by": "claude_agent_sdk|template", "model": "claude-opus-5-5"|null,
               "citations": ["LAMC 12.08 C", "..."], "tool_calls": ["lookup_parcel", "get_zoning_rules"] },
  "data": { "mode": "postgis|fixtures", "vintage": { "zoning": "2025-10-01", "parcels": null } },
  "warnings": [ "Expected values for this fixture site are unverified", "..." ]
}
```

Flags are **always** emitted for every key in the list above that has a dataset in the catalogue
(status `no` when nothing intersects, `unknown` when the dataset is not loaded in the current store),
plus `sb9` and `adu` as computed flags.

Other endpoints: `GET /health` → `{status, data_mode, rules_version, summary_backend}`;
`GET /rules/{zone_string}` → envelope for an arbitrary zone with optional `?hillside=true&lot_area_sqft=...`;
`GET /datasets` → the catalogue (for the docs/data page).

## 4. Summary agent (`apps/api/lapc_api/agent/`)

* `async def write_summary(report: FeasibilityReport, *, settings) -> SummarySection`.
* Backend selection: `ANTHROPIC_API_KEY` set → `ClaudeAgentSummaryWriter`; otherwise `TemplateSummaryWriter`.
* Claude Agent SDK (`claude_agent_sdk`, installed v0.2.x) usage: in-process MCP tools via
  `@tool(name, description, schema)` + `create_sdk_mcp_server(name="lapc", tools=[...])`;
  `query(prompt=..., options=ClaudeAgentOptions(model=settings.summary_model, system_prompt=..., mcp_servers={"lapc": server},
  allowed_tools=["mcp__lapc__lookup_parcel", "mcp__lapc__get_zoning_rules", "mcp__lapc__explain_rule"], tools=[],
  permission_mode="bypassPermissions", max_turns=8, env={"ANTHROPIC_API_KEY": key}))`.
  Iterate messages; the final `ResultMessage.result` is the summary text. Tools:
  * `lookup_parcel(address_or_apn: str)` → JSON of the SiteLookup already computed for this report (no new network call).
  * `get_zoning_rules(zone_string: str, hillside: bool)` → envelope items with citations.
  * `explain_rule(rule_id: str)` → the rule's explanation + citation.
* System prompt rules: write for an architect/owner; every numeric statement cites an LAMC section in parentheses;
  never say "approved"/"compliant"; end with the one-line disclaimer; 180–320 words (an instruction to the
  Claude writer; the template fallback lists every applicable row and is not length-bound); markdown with 3 short sections
  (What you can build, Constraints and overlays, Next steps).
* Tests mock `claude_agent_sdk.query` (monkeypatch an async generator yielding `AssistantMessage` then `ResultMessage`).

## 5. Web (`apps/web`)

* Next.js 15 app router, TypeScript strict, Tailwind, shadcn/ui components checked into `components/ui`.
* Pages: `/` address form (+ example addresses = the three test sites) → `/report?address=...` renders the report:
  MapLibre map (parcel polygon, centroid marker, style from `NEXT_PUBLIC_MAP_STYLE`, graceful fallback to a plain
  background when tiles cannot load), zoning card, envelope table, flags with explanations (colour by severity),
  SB 9 / ADU cards, Claude summary (markdown), disclaimer banner top and bottom, "Download JSON".
* API base: `NEXT_PUBLIC_API_URL`; `next.config` rewrites `/api/:path*` → API so the browser can also call same-origin.
* `lib/api.ts` has TypeScript types mirroring section 3 exactly. `pnpm test` runs vitest unit tests for the
  pure helpers (zone string formatting, flag grouping). `pnpm typecheck` = `tsc --noEmit`.
