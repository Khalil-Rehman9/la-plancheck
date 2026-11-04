# Phase 2 contracts (internal)

PDF plan pre-check for LA residential zoning: drawing-set ingestion, extracted facts, findings,
sheet markups, jobs, storage, accounts, billing, printable reports, correction prediction.

This file pins every interface between the Phase 2 work packages so that several engineers can
build in parallel without talking. Phase 1 interfaces are unchanged and live in
`docs/dev/PHASE1_CONTRACTS.md`; reuse them, never duplicate them. Where this file and a Phase 1
module disagree, this file wins for Phase 2 code and the Phase 1 tests must keep passing.

The canonical sample `PlanCheckReport` is `docs/dev/fixtures/plancheck_report.sample.json`
(architect-owned, read-only for builders). The API package validates it against its pydantic
models; the web package copies it into `apps/web/lib/__fixtures__/` and builds against it.

## 0. Product principles (non-negotiable, restated for Phase 2)

1. **The LLM extracts and explains; deterministic versioned rules decide.** Claude (vision) may
   read a sheet and propose a fact with a confidence. It never decides pass/fail. Every
   `Finding` is produced by `lapc_rules.run_checks` from the versioned YAML pack.
2. **The AI never approves.** No code path, prompt, template, UI label or PDF says "approved",
   "approval", "compliant" or "compliance" about the project. `FORBIDDEN_WORDS` from
   `lapc_api.agent.prompts` applies to every generated text.
3. **Every surface says "pre-check, not approval":** every API report (`disclaimer`), every page
   of every PDF (footer), every web page (banner top and bottom), every printed view.
4. **Every finding carries `rule_id`, `citation` (LAMC / Gov. Code) and `sheet_refs`.** The
   `sheet_refs` key is always present. It is the union of the sources of the facts in `fact_keys`
   that exist in the proposal (`ok` **and** `needs_info` facts; `needs_info` facts keep their
   sources). A finding decided from site facts alone (e.g. `min_lot_area` with the Assessor lot
   area when the drawings state no lot area) may therefore have `sheet_refs == []`; the API then
   appends the warning `"Finding <id> (<rule_id>) was decided from site data only; no sheet
   reference."`. The test suite asserts, for the synthetic corpus (whose cover sheets always carry
   the project data), that every finding with `status in {pass, fail}` has >= 1 sheet ref.
5. **Below the per-fact confidence threshold a fact is `needs_info`, never guessed.** The checks
   then report `needs_info`, never a value.
6. **No building-code text (CBC/CRC/ICC) is written into this repo.** Phase 2 is zoning only.
7. **ePlanLA submission is never automated; ZIMAS is never scraped.**
8. **No Archistar code, rule packs, UI or brand.**
9. **Numbers entered from memory are `review_status: needs_verification`, never `verified`.**
   This applies to the curated corrections table and any new rule.
10. **Nothing that could not be verified in the build environment is claimed verified.** Mark it in
    a code comment, in the docs and in your report, with the exact command a developer runs later.

## 1. Repo layout after Phase 2 (ownership in brackets)

```
packages/extract/              [extract]  python package `lapc_extract` + tests + benchmarks tooling
  lapc_extract/{__init__,models,dimensions,ingest_pdf,ingest_dxf,classify,backends/,facts,
               raster,synth,benchmark,__main__}.py
  tests/
  pyproject.toml
benchmarks/                    [extract]  README.md + .gitkeep; synthetic/ real/ reports/ are gitignored
packages/corrections/          [corrections]  python package `lapc_corrections` + tests
  lapc_corrections/{__init__,models,table,predict,training/{ingest,normalise,label,fit,__main__}}.py
  lapc_corrections/data/corrections.yaml          curated, cited table
  lapc_corrections/data/sample_letters/           tiny synthetic sample (3 files) + README
  tests/
  pyproject.toml
packages/rules/                [rules]    `lapc_rules` + findings module + check extensions + tests
  lapc_rules/findings.py       NEW: ProposalFact, Proposal, SheetRef, Finding, run_checks, facts_for_checks
packages/geo/                  unchanged (nobody touches it in Phase 2)
apps/api/                      [api]      `lapc_api`: jobs, db, storage, auth, billing, pdf, plancheck
  lapc_api/db/{__init__,connection,migrate,migrations/0001_app.sql,repo}.py
  lapc_api/storage/{__init__,base,local,s3}.py
  lapc_api/jobs/{__init__,runner,celery_app,tasks,pipeline}.py
  lapc_api/routers/{plancheck,billing,account}.py
  lapc_api/services/{plancheck,markups,proposal}.py
  lapc_api/agent/plancheck_summary.py   (+ plancheck_tools.py, plancheck_prompts.py)
  lapc_api/pdf/{__init__,base,feasibility_pdf,plancheck_pdf}.py
  lapc_api/{auth,billing,observability}.py
  tests/
apps/web/                      [web]      Next.js: /plancheck, /plancheck/[id], /report/print, lib, tests, e2e
docs/, README.md, CONTRIBUTING.md, Makefile, docker-compose.yml, .env.example,
.github/workflows/ci.yml, scripts/, infra/          [infra]   (root pyproject.toml and .gitignore were
                                                     already edited by the architect; infra finishes them)
docs/dev/PHASE2_CONTRACTS.md, docs/dev/fixtures/   [architect]  read-only
```

Exclusive ownership: a builder edits only files under its own directories. Shared files
(`pyproject.toml`, `.gitignore`, `uv.lock`) are touched only by `infra` (and `uv.lock` only by the
integrator's single `uv sync`). `docs/dev/PHASE2_CONTRACTS.md` and `docs/dev/fixtures/` are
architect-owned even though `docs/` belongs to `infra`: `infra` never edits them. `apps/web/.env.example`
belongs to `web`.

Wave-1 cross-dependency (`extract` -> `rules`): `extract` and `rules` are built at the same time, so
`lapc_extract/models.py` imports `SheetRef`, `ProposalFact`, `FACT_KEYS`, `FACT_SPECS` from
`lapc_rules.findings` inside `try:` and, on `ImportError`, defines byte-identical copies of the
pinned definitions in section 3 (comment: `# TEMPORARY fallback until lapc_rules.findings lands;
the integrator deletes this branch`). The integrator removes the fallback once both packages are
in and re-runs the suite. `lapc_api` never relies on class identity: it rebuilds every fact with
`ProposalFact.model_validate(fact.model_dump())` before putting it into a `Proposal`.

### Python workspace rules

* One uv workspace, one `.venv` at the root (python 3.12). **Never run `uv sync`, `uv add`,
  `uv lock` or `pip install`.** Every dependency you need is already importable in the venv
  (see the list below). Declare it in your package's `pyproject.toml` `dependencies` anyway with a
  conservative floor version, and list it under `new_deps` in your report. The integrator runs
  `uv sync` once at the end; because the venv was pre-populated by hand, **anything not declared
  in a `pyproject.toml` disappears at that point** - so declare everything you import.
* The root `pyproject.toml` already lists `packages/extract` and `packages/corrections` as
  workspace members, their tests under `testpaths`, a `redis` pytest marker and the first-party
  names for isort. A `.pth` file in the venv puts `packages/extract` and `packages/corrections` on
  `sys.path`, so `import lapc_extract` works before `uv sync` as long as the package directory
  contains `lapc_extract/__init__.py`.
* Importable now: fastapi, uvicorn, httpx, pydantic, pydantic-settings, psycopg[binary],
  shapely, pyproj, pyyaml, tenacity, claude-agent-sdk 0.2.x, anthropic 2.x, pymupdf (import
  `pymupdf`, not `fitz`), ezdxf 1.4, celery[redis] 5.6, redis 8, boto3, stripe 16, pyjwt[crypto]
  2.15, reportlab 5, python-multipart, sentry-sdk 2.73, numpy, pypdf, pillow 13, ifcopenshell,
  voyageai. **Not installed:** scikit-learn, langfuse, opencv (OpenCV is deliberately not used).
* Ruff: line length 100, rules E/F/I/B/UP/W, `ruff format`. Run
  `.venv/bin/ruff check . && .venv/bin/ruff format --check .` before you finish.
* Tests: `cd /home/user/la-plancheck && LAPC_DATA_MODE=fixtures .venv/bin/pytest -q <your tests>`.
  Every test passes offline. `@pytest.mark.postgis` tests need Postgres at `DATABASE_URL` and
  skip when unreachable; `@pytest.mark.redis` tests need Redis at `REDIS_URL` and skip when
  unreachable; `@pytest.mark.live` tests are skipped unless `LAPC_LIVE=1` (root `conftest.py`).
* Test isolation for the API suite: `apps/api/tests/conftest.py` pins, before importing
  `lapc_api.main`, `LAPC_APP_DB=sqlite`, `LAPC_APP_SQLITE_PATH=<session tmp dir>/app.sqlite3`,
  `LAPC_STORAGE=local`, `LAPC_STORAGE_DIR=<session tmp dir>/uploads`, `LAPC_JOBS_MODE=inline`,
  `LAPC_AUTH_MODE=none`, `LAPC_BILLING_MODE=off`, `LAPC_VISION_BACKEND=deterministic` and unsets
  `ANTHROPIC_API_KEY`, `SENTRY_DSN`, `LANGFUSE_*`, `STRIPE_*`, `CLERK_*`. Only the
  `postgis`-marked app-DB tests and the `redis`-marked Celery tests touch a service; every other
  test is hermetic. Tests that need another mode build their own `Settings(...)` and `create_app`.

### Environment facts the builders can rely on

* Postgres 16 + PostGIS 3.4 + pgvector at `postgresql://lapc:lapc@localhost:5432/lapc` (the
  architect started the local cluster with `pg_ctlcluster 16 main start`; if `pg_isready -h
  localhost` says no response, run that command, then re-run the `postgis` tests).
* Redis at `redis://localhost:6379/0` (`redis-cli ping` -> PONG). Use database `/1` for tests.
* No Docker daemon; compose files cannot be run here, only validated (`docker compose config` is
  also unavailable - validate YAML by loading it with `yaml.safe_load`).
* Network: PyPI, npm, github.com / raw.githubusercontent.com, fonts.googleapis.com only. Anthropic,
  Stripe, Clerk, S3, Sentry, Langfuse and every GIS host are blocked. `ANTHROPIC_API_KEY` is unset.
* Playwright 1.63 + Chromium are preinstalled for node (`require('playwright')`).

## 2. Environment variables (all read by `lapc_api.settings.Settings`; defaults in brackets)

| var | default | meaning / modes |
|---|---|---|
| `LAPC_JOBS_MODE` | `inline` | `inline`: run the pipeline in a worker thread inside the API process (dev-lite, tests). `celery`: enqueue on Redis; a separate `celery` worker runs it. |
| `REDIS_URL` | `redis://localhost:6379/0` | Celery broker and result backend. |
| `LAPC_APP_DB` | `auto` | Application tables (jobs, reports, accounts, credits, usage). `postgres`: require `DATABASE_URL`. `sqlite`: file at `LAPC_APP_SQLITE_PATH`. `auto`: Postgres when reachable, else SQLite. |
| `LAPC_APP_SQLITE_PATH` | `data/app.sqlite3` | SQLite fallback file (relative to repo root; gitignored). Tests use a temp dir. |
| `LAPC_STORAGE` | `local` | `local` or `s3`. |
| `LAPC_STORAGE_DIR` | `data/uploads` | LocalStorage root (gitignored). |
| `LAPC_S3_BUCKET`, `LAPC_S3_PREFIX` (`plancheck/`), `LAPC_S3_REGION` (`us-west-2`), `LAPC_S3_ENDPOINT_URL` (unset) | | S3Storage. Never exercised live here; tests use `botocore.stub.Stubber`. |
| `LAPC_UPLOAD_MAX_MB` | `60` | Upload size limit -> `413 upload_too_large`. |
| `LAPC_VISION_BACKEND` | `auto` | `auto`: `claude` when `ANTHROPIC_API_KEY` is set, else `deterministic`. `deterministic` / `claude` force one. |
| `LAPC_VISION_MODEL` | `claude-sonnet-5-5` | Model for `ClaudeVisionBackend` (Anthropic Messages API with image blocks). |
| `LAPC_SUMMARY_MODEL` | `claude-opus-5-5` | Phase 1; also used by the plan-check summary writer. |
| `LAPC_EXTRACT_THRESHOLDS` | unset | Optional JSON object overriding per-fact confidence thresholds, e.g. `{"default":0.6,"lot_area_sqft":0.7}`. |
| `LAPC_RASTER_DPI` | `72` | DPI for sheet rasters served by `GET .../sheets/{n}.png` (thumbnails are resized from it). |
| `LAPC_AUTH_MODE` | `none` | `none`: every request is user `anonymous`. `clerk`: `Authorization: Bearer <Clerk session JWT>` verified against `CLERK_JWKS_URL` (RS256) with `CLERK_ISSUER` as `iss`; missing/invalid -> `401 unauthorized`. |
| `CLERK_JWKS_URL`, `CLERK_ISSUER`, `CLERK_AUDIENCE` (optional) | unset | Clerk verification inputs. |
| `LAPC_BILLING_MODE` | `off` | `off`: jobs are free. `stripe`: a job needs one available credit (`402 payment_required`); `POST /billing/checkout` creates a Stripe Checkout Session; `POST /billing/webhook` verifies `Stripe-Signature` and grants credits. |
| `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_ID`, `LAPC_BILLING_SUCCESS_URL`, `LAPC_BILLING_CANCEL_URL` | unset | Stripe inputs. |
| `LAPC_CREDITS_PER_CHECKOUT` | `1` | Credits granted per completed checkout session. |
| `SENTRY_DSN` | unset | `sentry_sdk.init` only when set. |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` | unset | Langfuse client only when all keys set **and** the `langfuse` package imports; otherwise a no-op recorder. |
| `LAPC_PUBLIC_API_URL` | unset | Absolute base for links in PDFs/JSON (`links.*`, `thumbnail_url`); when unset links are root-relative paths as in the sample. |
| `LAPC_CORRECTIONS_MODEL` | unset | Path to a saved `lapc_corrections` model (`FrequencyModel`/`SklearnModel` JSON). Unset -> curated table only. |
| `NEXT_PUBLIC_AUTH_MODE` | `none` | Web: `none` / `clerk`; `clerk` shows the account menu and sends the bearer token (Clerk JS is **not** installed here; see section 9). |
| `NEXT_PUBLIC_BILLING_MODE` | `off` | Web: `off` / `stripe`; `stripe` shows the credits badge and "Buy credits" button. |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | Phase 1. |

`Settings` gains the fields with the same `AliasChoices` pattern as Phase 1 (`validation_alias=
AliasChoices("LAPC_JOBS_MODE", "jobs_mode")`), lowercases mode strings, resolves relative paths
through `resolve_repo_path`, treats blank strings as unset for every key/secret, and exposes
properties `vision_backend_resolved: Literal["claude","deterministic"]`, `app_db_resolved` (after
the reachability probe, filled by `lapc_api.db.connect`), `auth_enabled`, `billing_enabled`.
`GET /health` adds `jobs_mode`, `app_db` (`postgres|sqlite`), `storage`, `vision_backend`,
`auth_mode`, `billing_mode`.

## 3. `lapc_rules` additions (package `rules`)

New module `lapc_rules/findings.py`, exported from `lapc_rules/__init__.py`:

```python
from lapc_rules import (
    SheetRef, ProposalFact, Proposal, Finding, FindingStatus, ProjectType, FactMethod, FactStatus,
    CoordSpace, Severity, FactSpec, FACT_SPECS, FACT_KEYS, CHECK_FACT_KEYS, CHECK_UNITS,
    SEVERITY_BY_STATUS, primary_fact_key, run_checks, facts_for_checks, finding_from_check,
)
```

### Models (pydantic v2, `extra="forbid"` on the YAML-free models is NOT required; keep them plain `BaseModel`)

```python
ProjectType   = Literal["single_family", "duplex", "small_multifamily", "adu"]
FactMethod    = Literal["text_table", "dimension_string", "vision", "computed", "manual"]
FactStatus    = Literal["ok", "needs_info"]
FindingStatus = Literal["pass", "fail", "needs_info", "not_applicable"]   # == CheckStatus
CoordSpace    = Literal["pdf_points", "raster_px"]
Severity      = Literal["info", "caution", "blocker"]  # fail -> blocker, needs_info -> caution, else info

class SheetRef(BaseModel):
    sheet_number: str | None = None      # "A-1"
    sheet_title: str | None = None       # "SITE PLAN"
    page_index: int                      # 0-based page in the uploaded file
    bbox: list[float] | None = None      # [x0, y0, x1, y1] in coord_space, origin top-left
    coord_space: CoordSpace = "pdf_points"
    raw_text: str | None = None          # the text the fact was read from

class ProposalFact(BaseModel):
    key: str                             # one of FACT_KEYS (unknown keys are allowed but ignored by checks)
    label: str
    value: float | int | str | bool | dict[str, float] | None = None   # None when status == "needs_info"
    unit: str | None = None              # "ft", "sq ft", "spaces", "units", "stories", None
    confidence: float = Field(ge=0, le=1)
    status: FactStatus = "ok"
    method: FactMethod
    sources: list[SheetRef] = []
    note: str | None = None

class Proposal(BaseModel):
    project_type: ProjectType | None = None
    source: Literal["manual", "extraction"] = "manual"
    facts: dict[str, ProposalFact]       # keyed by ProposalFact.key

    @classmethod
    def from_simple(cls, values: dict[str, Any], *, project_type: ProjectType | None = None) -> "Proposal":
        """{"proposed_height_ft": 30, "stories": 2} -> facts with method="manual", confidence=1.0, status="ok".
        A value may also be a dict {"value", "unit", "confidence", "status", "note"}."""

class Finding(BaseModel):
    finding_id: str                      # "f-001" ... stable within one report (ordinal of the applicable rule list)
    rule_id: str
    title: str                           # rule.title
    category: RuleCategory
    check: str
    status: FindingStatus
    measured: int | float | str | None = None
    limit: int | float | str | None = None
    unit: str | None = None              # from CHECK_UNITS (height -> "ft", floor_area -> "sq ft", ...)
    message: str                         # CheckResult.message
    explanation: str                     # rule.explanation
    citation: Citation
    sheet_refs: list[SheetRef] = []      # union of sources of the facts in fact_keys that were present
    fact_keys: list[str]                 # the facts this check reads (from CHECK_FACT_KEYS, yard-resolved)
    review_status: ReviewStatus
    severity: Severity
```

### Fact vocabulary (`FACT_KEYS`, the one shared vocabulary for extraction, checks, API and web)

Site facts (from `SiteFacts` / the parsed zone, filled by the API, never extracted):
`lot_area_sqft` (also extractable; the API prefers the Assessor value and warns on a >10 % gap),
`lot_width_ft`, `lot_depth_ft`, `average_slope_pct`, `height_district`, `near_major_transit`,
`buildable_area_sqft`.

Proposal facts (extracted or hand-entered):
`building_footprint_sqft`, `lot_coverage_pct`, `proposed_rfa_sqft`, `floor_area_by_level`
(dict level->sq ft), `proposed_height_ft`, `height_datum` (`grade|datum|unknown`), `roof_slope_pct`,
`stories`, `front_setback_ft`, `side_setback_ft` (the smaller side), `rear_setback_ft`,
`parking_spaces`, `parking_covered`, `parking_uncovered`, `open_space_sqft`, `proposed_units`,
`units_by_habitable_rooms` (dict lt3/eq3/gt3), `adu_present` (bool), `adu_type`
(`detached|attached|jadu`), `adu_floor_area_sqft`, `adu_height_ft`, `adu_side_setback_ft`,
`adu_rear_setback_ft`.

`FACT_SPECS: dict[str, FactSpec]` (`FactSpec(label: str, unit: str | None, kind: Literal["site",
"proposal"])`) is the single label/unit table that extraction, the API, the PDFs and the web
import; `FACT_KEYS = tuple(FACT_SPECS)`. Labels and units (pinned; the sample fixture uses them):

| key | label | unit |
|---|---|---|
| `lot_area_sqft` | Lot area | sq ft |
| `lot_width_ft` / `lot_depth_ft` | Lot width / Lot depth | ft |
| `average_slope_pct` | Average slope | % |
| `height_district` | Height district | None |
| `near_major_transit` | Near major transit | None |
| `buildable_area_sqft` | Buildable area | sq ft |
| `building_footprint_sqft` | Building footprint | sq ft |
| `lot_coverage_pct` | Lot coverage | % |
| `proposed_rfa_sqft` | Residential floor area (total) | sq ft |
| `floor_area_by_level` | Floor area by level | sq ft |
| `proposed_height_ft` | Building height | ft |
| `height_datum` | Height measured from | None |
| `roof_slope_pct` | Roof slope | % |
| `stories` | Stories | stories |
| `front_setback_ft` / `side_setback_ft` / `rear_setback_ft` | Front setback / Side setback (smallest) / Rear setback | ft |
| `parking_spaces` / `parking_covered` / `parking_uncovered` | Parking spaces (total) / Covered parking spaces / Uncovered parking spaces | spaces |
| `open_space_sqft` | Usable open space | sq ft |
| `proposed_units` | Dwelling units | units |
| `units_by_habitable_rooms` | Units by habitable rooms | units |
| `adu_present` | ADU on the plans | None |
| `adu_type` | ADU type | None |
| `adu_floor_area_sqft` | ADU floor area | sq ft |
| `adu_height_ft` | ADU height | ft |
| `adu_side_setback_ft` / `adu_rear_setback_ft` | ADU side setback / ADU rear setback | ft |

`CHECK_FACT_KEYS: dict[str, list[str]]` lists, per registered check name, the fact keys the
check reads, **primary (measured) key first**; `{yard}` is resolved from `rule.params["yard"]`
(default `front`). Pinned (a test asserts every name in `known_checks()` has an entry and every
listed key is in `FACT_KEYS`):

```python
CHECK_FACT_KEYS = {
    "max_height": ["proposed_height_ft", "height_datum", "roof_slope_pct", "stories", "height_district"],
    "min_setback": ["{yard}_setback_ft", "lot_depth_ft", "lot_width_ft", "stories"],
    "max_rfa_ratio": ["proposed_rfa_sqft", "lot_area_sqft", "height_district"],
    "max_rfa_hillside_slope_band": ["proposed_rfa_sqft", "lot_area_sqft", "average_slope_pct"],
    "min_lot_area": ["lot_area_sqft", "lot_width_ft"],
    "max_density": ["proposed_units", "lot_area_sqft"],
    "max_lot_coverage": ["lot_coverage_pct", "building_footprint_sqft", "lot_area_sqft"],
    "min_open_space": ["open_space_sqft", "proposed_units", "units_by_habitable_rooms"],
    "min_parking": ["parking_spaces", "parking_covered", "proposed_units", "units_by_habitable_rooms", "near_major_transit"],
    "adu_allowance": ["adu_present", "adu_type", "adu_floor_area_sqft", "adu_height_ft", "adu_side_setback_ft", "adu_rear_setback_ft", "near_major_transit"],
    "informational": [],
}
CHECK_UNITS = {"max_height": "ft", "min_setback": "ft", "max_rfa_ratio": "sq ft", "max_rfa_hillside_slope_band": "sq ft",
               "min_lot_area": "sq ft", "max_density": "units", "max_lot_coverage": "%", "min_open_space": "sq ft",
               "min_parking": "spaces", "adu_allowance": "sq ft", "informational": None}
SEVERITY_BY_STATUS = {"fail": "blocker", "needs_info": "caution", "pass": "info", "not_applicable": "info"}
```

This table is how `sheet_refs`, `fact_keys` and the markups are filled deterministically.
`primary_fact_key(rule) -> str` returns the yard-resolved first entry (used by the API's markups).

### Functions

```python
def facts_for_checks(site: SiteFacts, parsed_zone: ParsedZone, proposal: Proposal | None) -> dict[str, Any]:
    """Flat facts dict for run_check: site.model_dump() + height_district from the zone +
    every proposal fact with status == "ok" (value only). needs_info facts are omitted so the
    check itself returns needs_info. Proposal lot_area_sqft never overrides a non-None site value."""

def finding_from_check(rule: Rule, result: CheckResult, proposal: Proposal | None, ordinal: int) -> Finding

def run_checks(pack: RulePack, parsed_zone: ParsedZone, site: SiteFacts, proposal: Proposal | None,
               *, include_informational: bool = False) -> list[Finding]:
    """applicable_rules(pack, parsed_zone, site) minus category "sb9" (and minus "informational"
    unless include_informational) -> run_check(rule, facts_for_checks(...)) -> Finding per rule,
    in pack order, finding_id f-001... When proposal is None nothing is guessed: no finding is
    decided from a proposal fact; only checks that read site facts alone (min_lot_area) may still
    pass/fail, every other finding is needs_info or not_applicable (adu_allowance)."""
```

**Value oracle.** `docs/dev/fixtures/plancheck_report.sample.json` was regenerated with Phase 1
`run_check` plus the ADU branch below, for the Getty House site (`feasibility.parcel`:
`lot_area_sqft 39005.8, lot_width_ft 150.01, lot_depth_ft 260.02`, `hpoz: true`, zone `R1-1`) and
the sample's `facts` (site lot area wins over the drawings' 39,005). `run_checks(default_pack(),
parse_zone_string("R1-1"), SiteFacts(lot_area_sqft=39005.8, lot_width_ft=150.01,
lot_depth_ft=260.02, hpoz=True), Proposal(source="extraction", project_type="single_family",
facts=<sample facts>))` must return exactly the sample's nine findings in this order with these
`finding_id`/`rule_id`/`status`/`measured`/`limit` (compare numerically, `17552.6` is the rounded
limit the check returns):
`f-001 r1.lot_area pass 39005.8/5000`, `f-002 r1.density pass 1/1`, `f-003 r1.front_yard pass
20/20`, `f-004 r1.side_yard fail 4.5/5`, `f-005 r1.rear_yard needs_info None/15`,
`f-006 bmo.rfa.r1 pass 6850/17552.6`, `f-007 bmo.height.single_family fail 34.5/33`,
`f-008 parking.single_family pass 2/2`, `f-009 adu.state_standards not_applicable None/None`
("No ADU proposed on the drawings."). `sheet_refs` lengths: 1, 2, 2, 2, 2, 2, 3, 2, 1
(dedup key `(page_index, tuple(bbox), raw_text)`; the lot-area "property line" source counts).

ADU rules: `check_adu_allowance` returns `not_applicable` (message "No ADU proposed on the
drawings.") when `facts.get("adu_present") is False`, **or** when none of `adu_present`,
`adu_type`, `adu_floor_area_sqft` is present in `facts` (so `run_checks` with `proposal=None`
yields not_applicable). `{"adu_type": "detached"}` alone still returns `needs_info` (existing test
`test_adu_allowance` keeps passing). Also extend:
`check_max_height` to use `height_datum == "unknown"` -> `needs_info` with message asking for the
datum (when `height_datum` key is present and equals `unknown`); `check_min_parking` to read
`parking_covered` when `params.get("covered")` is true and the fact exists (fail when covered
spaces are fewer than required). Keep every existing check test green and add pass/fail/
needs_info/not_applicable tests for the new branches.

CLI: `python -m lapc_rules check "R1-1" --lot-area 39005 --facts '{"proposed_height_ft": 34.5, ...}'`
prints the findings as JSON (reuses `run_checks`).

## 4. `lapc_extract` (package `extract`)

```python
from lapc_extract import (
    extract_drawing_set,            # the one entry point
    DrawingSet, Sheet, SheetKind, PageText, TextSpan, VectorPath, ExtractionResult, ExtractedFact,
    SheetClassification, VisionFactCandidate, UnsupportedFormat, ExtractionError,
    ingest, ingest_pdf, ingest_dxf, classify_sheets, extract_facts,
    parse_dimension, find_dimensions, ParsedDimension, DimensionParseError, DEFAULT_THRESHOLDS, resolve_thresholds,
    SheetUnderstanding, DeterministicBackend, ClaudeVisionBackend, get_backend,
    render_sheet_png,
)
```

`ExtractedFact` is `lapc_rules.ProposalFact` re-exported (identical type, same `SheetRef`), so no
translation layer exists between extraction, checks and the API.

### Models

```python
SheetKind = Literal["site_plan", "floor_plan", "elevation", "section", "title", "area_table", "other"]

class TextSpan(BaseModel):   text: str; bbox: list[float]; size: float; font: str | None = None
class PageText(BaseModel):   spans: list[TextSpan]; full_text: str
class VectorPath(BaseModel): kind: Literal["line", "rect", "polyline", "curve"]; points: list[list[float]]; width: float; closed: bool
class Sheet(BaseModel):
    page_index: int; width: float; height: float; coord_space: CoordSpace   # pdf_points for PDF, raster_px for DXF
    text: PageText; paths: list[VectorPath]
    sheet_number: str | None; title: str | None; kind: SheetKind = "other"
    classification_confidence: float = 0.0; classification_method: Literal["heuristic", "vision"] = "heuristic"
    title_block_bbox: list[float] | None = None
class DrawingSet(BaseModel):
    format: Literal["pdf", "dxf"]; path: str; page_count: int; sheets: list[Sheet]; sha256: str
class ExtractionResult(BaseModel):
    drawing_set: DrawingSet; facts: list[ExtractedFact]; backend: str; vision_model: str | None
    thresholds: dict[str, float]; pipeline_version: str = "2.0.0"; warnings: list[str]
```

### Functions

```python
def ingest(path: str | Path) -> DrawingSet                 # by extension: .pdf / .dxf; anything else (incl. .dwg) raises UnsupportedFormat
def ingest_pdf(path) -> DrawingSet                         # PyMuPDF: page.get_text("dict") spans, page.get_drawings() paths; width/height in points
def ingest_dxf(path) -> DrawingSet                         # ezdxf: TEXT/MTEXT/DIMENSION text, LINE/LWPOLYLINE/POLYLINE/CIRCLE paths; one "sheet" per layout (paperspace layouts, else modelspace); coords mapped to a raster_px space of 1600 px wide
def classify_sheets(ds: DrawingSet, backend: SheetUnderstanding | None = None) -> DrawingSet
    # deterministic first: title-block text (bottom-right 30% x 20% region, else whole page) regexes for sheet numbers
    # (A-0, A0.0, A1.0, A-101, SP-1, C-1, T-1, G-001, L-1, E-1 ...) and title keywords
    # (SITE PLAN / PLOT PLAN -> site_plan; FLOOR PLAN -> floor_plan; ELEVATION -> elevation; SECTION -> section;
    #  COVER / TITLE / PROJECT DATA / GENERAL NOTES / INDEX -> title; AREA TABLE / AREA CALC / FLOOR AREA -> area_table).
    # Confidence 0.95+ when number+keyword agree, 0.7 keyword only, 0.5 number family only, 0.2 none -> "other".
    # The backend (if any) is consulted only for sheets below 0.7 and may override kind with its own confidence.
def extract_facts(ds: DrawingSet, *, backend: SheetUnderstanding, thresholds: dict[str, float], project_type: ProjectType | None = None) -> list[ExtractedFact]
def extract_drawing_set(path, *, backend: SheetUnderstanding | None = None, thresholds: dict[str, float] | None = None, project_type=None, settings_overrides: dict | None = None) -> ExtractionResult
def render_sheet_png(ds: DrawingSet, page_index: int, *, dpi: int = 72, max_width_px: int | None = None) -> bytes
    # PDF: PyMuPDF pixmap; DXF: Pillow renderer of the paths/text in the raster_px space (no matplotlib)
```

### Dimension parser (`lapc_extract/dimensions.py`, must have its own test module with >= 30 cases)

`parse_dimension(text: str) -> ParsedDimension(value_ft: float, raw: str, unit_in: Literal["ft_in","ft","in","mm","m","sqft","sqm"])`.
Accepts `25'-6"`, `25' 6"`, `25'-6 1/2"`, `25'6"`, `25.5'`, `25 FT`, `6"`, `7620 mm`, `7.62 m`,
`1,250 SF`, `1250 SQ. FT.`, `116 m²`, unicode primes `′ ″`, leading `±` / `+/-`, trailing `TYP.`,
`V.I.F.`, `CLR.`, `MIN.`/`MAX.`; raises `DimensionParseError` on anything else (never guesses).
`find_dimensions(text) -> list[tuple[span, ParsedDimension]]` scans a string. Areas return
`value_ft` as square feet (name the field `value` with `kind: "length"|"area"` if you prefer; keep
the exported type stable and documented in the module docstring).

### Facts to extract, methods, default thresholds

| fact key | primary method | fallbacks | default threshold |
|---|---|---|---|
| `lot_area_sqft` | `text_table`: title/area-table labels `LOT AREA`, `SITE AREA`, `PARCEL AREA` + area string | `vision` | 0.70 |
| `building_footprint_sqft` | `text_table`: `FOOTPRINT`, `BUILDING AREA`, `LOT COVERAGE AREA` | `computed` from `lot_coverage_pct` x lot area; `vision` | 0.65 |
| `lot_coverage_pct` | `text_table` `LOT COVERAGE ... %` | `computed` footprint / lot | 0.65 |
| `proposed_rfa_sqft` | `text_table`: `TOTAL RFA`, `RESIDENTIAL FLOOR AREA`, `TOTAL FLOOR AREA`, `TOTAL LIVING AREA` | `computed`: sum of `floor_area_by_level` | 0.70 |
| `floor_area_by_level` | `text_table`: rows `FIRST FLOOR / 1ST FLOOR / LEVEL 1 / SECOND FLOOR ...` with areas | `vision` | 0.65 |
| `proposed_height_ft` | `dimension_string` on elevation/section sheets near `T.O. ROOF`, `TOP OF ROOF`, `RIDGE`, `MAX HEIGHT`, `BUILDING HEIGHT`; else `text_table` `HEIGHT:` in project data | `vision` | 0.60 |
| `height_datum` | `text_table`: `MEASURED FROM (EXISTING|NATURAL|FINISHED) GRADE` -> `grade`; `DATUM` -> `datum`; else `unknown` (status ok, value `unknown`) | `vision` | 0.50 |
| `stories` | `text_table`: `STORIES:`, `N-STORY`, `TWO STORY` | `computed`: number of levels in `floor_area_by_level` | 0.60 |
| `front_setback_ft` / `side_setback_ft` / `rear_setback_ft` | `dimension_string` on site plan near `F.Y.`, `FRONT YARD`, `FRONT SETBACK`, `S.Y.`, `SIDE YARD`, `R.Y.`, `REAR YARD` (side: the minimum of all side values) | `text_table` setback table; `vision` | 0.60 |
| `parking_spaces`, `parking_covered`, `parking_uncovered` | `text_table`: `PARKING: N COVERED, M UNCOVERED`, `GARAGE (2 CARS)`, `N SPACES` | `vision` | 0.60 |
| `open_space_sqft` | `text_table`: `USABLE OPEN SPACE`, `OPEN SPACE PROVIDED` | `vision` | 0.60 |
| `proposed_units` | `text_table`: `UNITS:`, `DWELLING UNITS`, `(N) UNITS`, `DUPLEX` -> 2, `SINGLE-FAMILY` -> 1 | `vision` | 0.65 |
| `adu_present`, `adu_type`, `adu_floor_area_sqft`, `adu_height_ft`, `adu_side_setback_ft`, `adu_rear_setback_ft` | `text_table`: `ADU`, `ACCESSORY DWELLING UNIT`, `JADU` and their areas/heights | `dimension_string` on ADU sheets; `vision` | 0.60 |

Always-emitted facts: `adu_present` is emitted for **every** set (`True` when an ADU/JADU label is
found, else `False` with method `computed`, confidence 0.85, note "No sheet, schedule or note
mentions an ADU/JADU.", sources = the units line when present) so that `adu_allowance` becomes
`not_applicable` rather than `needs_info`; `height_datum` is emitted whenever a height is found
(`unknown` when no datum note exists). `lot_area_sqft` carries a **second source** when the site
plan has a closed rect/polyline covering > 50 % of the page: `SheetRef(page_index=<site plan>,
bbox=<its bounding box>, raw_text="property line")` - the API draws it as the property-line
polyline markup and never uses it as a value source.

`DEFAULT_THRESHOLDS = {"default": 0.60, ...per-fact...}`; `resolve_thresholds(overrides)` merges
`LAPC_EXTRACT_THRESHOLDS` JSON. **Policy:** a candidate below its threshold is emitted with
`status="needs_info"`, `value=None`, its sources kept, and a `note` naming the threshold; a fact
with no candidate at all is emitted as `needs_info` with empty sources when the fact is relevant
to the `project_type` (ADU facts only when `adu_present` is true or the type is `adu`;
`open_space_sqft` / `units_by_habitable_rooms` only for `small_multifamily`). Confidence for
`text_table` = 0.9 when label and value are in the same span or adjacent spans on a title/
area_table sheet, 0.75 when on another sheet, minus 0.2 when two candidates disagree by >5 %;
`dimension_string` = 0.85 when the label is within 40 pt of the number on a site_plan/elevation
sheet, 0.6 when further; `computed` = min of inputs minus 0.05; `vision` = the model's own
confidence capped at 0.9. Document this in the module docstring; `docs/EXTRACTION.md` (infra)
copies it.

Out of scope and documented in the package README and `docs/EXTRACTION.md`: north arrow and
scale bar detection, scale inference from vector geometry, OCR of scanned (raster-only) PDFs (a
page with no text layer gets `warnings += ["page N has no text layer; scanned sets need the
vision backend"]`), DWG (convert to DXF first; `.dwg` raises `UnsupportedFormat`).

### Sheet-understanding backends (`lapc_extract/backends/`)

```python
class SheetUnderstanding(Protocol):
    name: str
    model: str | None
    def classify(self, sheet: Sheet, png: bytes) -> SheetClassification         # kind, confidence, title, sheet_number
    def read_facts(self, sheet: Sheet, png: bytes, wanted: list[str]) -> list[VisionFactCandidate]  # key, value, unit, confidence, bbox, raw_text
    def usage(self) -> dict[str, int | float]                                  # input_tokens, output_tokens, calls, cost_usd (0 for deterministic)

class DeterministicBackend:   # name "deterministic", model None; wraps the text heuristics, returns [] candidates for facts it cannot read
class ClaudeVisionBackend:    # name "claude", model from LAPC_VISION_MODEL
    def __init__(self, *, api_key: str, model: str = "claude-sonnet-5-5", client: anthropic.Anthropic | None = None, max_tokens: int = 4096)
def get_backend(mode: Literal["auto","deterministic","claude"], *, api_key: str | None, model: str) -> SheetUnderstanding
```

`ClaudeVisionBackend` uses the Anthropic Messages API (`anthropic.Anthropic().messages.create`)
with a base64 `image/png` block plus a text prompt listing the wanted fact keys and the sheet
text, and **structured output** via `output_config={"format": {"type": "json_schema", "schema": ...}}`
for a `{"sheet": {...}, "facts": [{"key","value","unit","confidence","bbox","raw_text"}]}`
object; it never asks for compliance. It accumulates `response.usage`. Failure policy: any
`anthropic.APIError` / `APIConnectionError` / timeout / JSON parse failure, or a response with
`stop_reason == "refusal"`, is caught **per sheet**; the backend returns the `DeterministicBackend`
result for that sheet and appends `"vision backend unavailable for page N (<ExceptionName>); deterministic
heuristics used"` to `ExtractionResult.warnings`. A job never fails because the vision service is
unreachable, and no usage is recorded for failed calls (`usage()` counts successful calls only).
`ExtractionResult.backend` stays `"claude"` with the warnings telling the truth. Tests inject a fake client
object with a `messages.create(**kwargs)` method returning a canned `Message`-shaped object and
assert the request shape (image block, model id, json schema) and the parsing/clamping of
confidences. The live path is `@pytest.mark.live` (`LAPC_LIVE=1 ANTHROPIC_API_KEY=...`), marked
unverified in the README.

### Synthetic benchmark generator (`python -m lapc_extract.synth`)

`python -m lapc_extract.synth --out benchmarks/synthetic [--seed 7] [--count-per-type 3] [--dxf]`
writes, per project type (`single_family`, `duplex`, `small_multifamily`, `adu`), drawing sets
`<type>_<nn>.pdf` with 4-6 letter/tabloid landscape pages (title block bottom-right on every sheet
with sheet number, title, project address = one of the three fixture addresses in
`packages/geo/fixtures/sites.json`, zone string, scale note), a cover sheet with a project-data
table, a site plan with property-line polyline and yard dimension strings in `ft-in` notation, a
floor-plan sheet with an area table (per level + total), an elevation sheet with a height
dimension and **always** a datum note (`HEIGHTS MEASURED FROM EXISTING GRADE`, so Phase 1
`run_check` and Phase 2 `run_checks` agree on the height finding), and for `adu` an ADU sheet.
Every truth sidecar also lists `adu_present` (`false` except for `adu` sets). Each set has a JSON sidecar
`<name>.truth.json`:

```json
{ "name": "single_family_01", "project_type": "single_family", "address": "605 S Irving Blvd, Los Angeles, CA 90005",
  "zone_string": "R1-1", "site": {"lot_area_sqft": 39005, "hillside_area": false, "...": "SiteFacts fields"},
  "sheets": [{"page_index": 0, "sheet_number": "A-0", "kind": "title"}, "..."],
  "facts": {"proposed_height_ft": 34.5, "front_setback_ft": 20, "...": "FACT_KEYS values"},
  "expected_findings": [{"rule_id": "bmo.height.single_family", "status": "fail"}, "..."],
  "perturbations": ["illegible_rear_setback"] }
```

`expected_findings` is computed by the generator with Phase 1 APIs only
(`applicable_rules(pack, parse_zone_string(zone), SiteFacts(**site))` + `run_check(rule, facts)`),
so `extract` does not depend on the `rules` package's Phase 2 work. Perturbations (seeded): an
illegible dimension (replaced by `1?'-0"`), a missing table row, a conflicting duplicate value,
mixed units (mm), rotated sheet text (90 deg), a sheet with no text layer (rasterised page).
`--dxf` also writes `<name>.dxf` (ezdxf: layouts per sheet with the same texts/lines) with the same
sidecar. Generation uses PyMuPDF (`page.insert_text`, `draw_line`, `insert_image` for the
rasterised variant); reportlab is allowed instead. The generator is deterministic for a seed
(a test checks sha256 stability of the sidecars, not of the PDF bytes).

The committed test corpus is **generated at test time** into `tmp_path` (fast: < 2 s per set).
`benchmarks/synthetic/` is gitignored; `benchmarks/README.md` explains how to add real sets:
`benchmarks/real/<set-id>/{set.pdf, truth.json, corrections.txt}` anonymised (strip owner names,
APNs replaced by the fixture APNs, address replaced), never committed, with the truth JSON written
from the actual LADBS correction letter items mapped to `rule_id`s.

### Benchmark harness (`python -m lapc_extract.benchmark`)

`python -m lapc_extract.benchmark --sets benchmarks/synthetic [--real benchmarks/real] --backend deterministic --out benchmarks/reports/<date>.md`
runs `extract_drawing_set` on every set, compares to the sidecar:

* fact-level: a fact is TP when `status == ok` and `|value - truth| <= tol` (tol 0.5 ft for
  lengths, 1 % for areas, exact for counts/bools/strings); FP when ok but wrong; FN when truth
  exists and the fact is `needs_info` or absent; precision/recall/F1 per fact key and overall;
  also `needs_info_rate` and the mean confidence of TPs vs FPs (calibration);
* finding-level: run `applicable_rules` + `run_check` with the extracted ok facts and compare
  `status` per `rule_id` against `expected_findings` (precision/recall per status);
* sheet classification accuracy;
* writes a Markdown report with one table per section and the exact command line, and a JSON
  twin next to it. `lapc_extract.benchmark.run(sets_dir, backend, ...) -> BenchmarkResult`
  (pydantic) is importable for tests. **Record the real numbers from this environment in your
  report**; `infra` copies them into `docs/EXTRACTION.md`. Target for the deterministic backend
  on the unperturbed synthetic sets: fact recall >= 0.9 and findings status accuracy >= 0.9; on
  the perturbed sets the illegible facts must be `needs_info` (precision stays >= 0.95). If you do
  not reach a target, report the number honestly rather than loosening the comparison.

## 5. `lapc_corrections` (package `corrections`)

```python
from lapc_corrections import (
    Correction, CorrectionTable, load_table, default_table, commonly_cited, TriggerFlags,
)
class Correction(BaseModel):   # YAML-authored, extra="forbid"
    correction_id: str          # "zon.height.datum"
    topic: Literal["setbacks","height","floor_area","lot_coverage","parking","open_space","density","hillside","hpoz","coastal","specific_plan","adu","sb9","general"]
    text: str                   # the correction as LADBS/City Planning phrase it (paraphrased, in plain English)
    citation: Citation          # lapc_rules.Citation (LAMC / Gov. Code), never a building-code section
    project_types: list[ProjectType]
    triggered_by: list[str]     # trigger flag names, see TriggerFlags; empty = always for those project types
    frequency: Literal["very_common","common","occasional"]
    source: Literal["curated","model"]
    review_status: Literal["verified","needs_verification"]   # all curated rows are needs_verification
    notes: str | None = None
class TriggerFlags(BaseModel):  # what the API passes in
    project_type: ProjectType | None; hillside_area: bool; hcr: bool; hpoz: bool; historic_resource: bool
    coastal_zone: bool; specific_plan: bool; vhfhsz: bool; near_major_transit: bool | None
    adu_present: bool; multi_family: bool; finding_categories_failed: list[str]; finding_categories_needs_info: list[str]
def commonly_cited(flags: TriggerFlags, table: CorrectionTable | None = None, *, limit: int = 12) -> list[Correction]
    # deterministic ordering: frequency rank, then topic matching a failed/needs_info finding category first, then id
```

Trigger flag names used in YAML `triggered_by`: `height`, `setbacks`, `rfa`, `lot_coverage`,
`parking`, `open_space`, `density`, `hillside`, `hcr`, `hpoz`, `historic_resource`, `coastal`,
`specific_plan`, `vhfhsz`, `transit`, `adu`, `multi_family`, `always`. `data/corrections.yaml`
ships >= 40 rows across every topic, each with an LAMC/Gov. Code citation and
`review_status: needs_verification` (they were written from knowledge of LADBS correction sheets
and the Zoning Code; the pack README says how to verify against published LADBS correction
sheets / Information Bulletins). The report shows them under **"Commonly cited for projects like
this"**, never as findings, and the API never maps a correction to a `Finding`.

Training scaffold `python -m lapc_corrections.training <ingest|normalise|label|fit|evaluate>`:
`ingest --in <dir of .txt/.pdf letters> --out data/work/raw.jsonl` (pypdf for PDF text);
`normalise` (split into numbered items, strip addresses/APNs/names with regexes, keep the cited
section); `label` (map each item to a `topic` by the cited LAMC section and keyword table; items
without a mappable section get `topic: general` and `needs_review: true`); `fit` (features: bag of
cited sections + topic + project type -> which `correction_id`s co-occur; uses scikit-learn
`LogisticRegression` **only if `import sklearn` succeeds**, else a pure-python frequency model
`FrequencyModel` with Laplace smoothing; both implement `predict(flags) -> list[(correction_id,
probability)]` and `save/load` JSON); `evaluate` (precision@k against a held-out split). The repo
ships `data/sample_letters/` with three **synthetic** letters (clearly labelled synthetic) so the
whole pipeline runs in tests; real letters are sourced by the developer (public LADBS correction
letters obtained through ePlanLA case records or design partners, anonymised) and kept out of git
(`data/work/` gitignored by the package `.gitignore`). `predict.py` exposes
`model_predictions(flags, model_path) -> list[Correction]` with `source="model"`; the API uses
it only when `LAPC_CORRECTIONS_MODEL` points at a saved model (default unset -> curated table only).

## 6. `lapc_api` (package `api`)

### 6.1 `POST /feasibility` with a proposal (schema 1.1)

Request gains a real `proposal`:
```json
{ "address": "605 S Irving Blvd, Los Angeles, CA 90005",
  "proposal": { "project_type": "single_family",
                "facts": { "proposed_height_ft": 34.5, "stories": 2, "front_setback_ft": 20,
                           "side_setback_ft": {"value": 4.5, "unit": "ft", "confidence": 1.0} } } }
```
`FeasibilityRequest.proposal: ProposalInput | None` where `ProposalInput(project_type, facts:
dict[str, Any])` is converted with `Proposal.from_simple(...)`. `FeasibilityReport` gains
`proposal: Proposal | None = None` and `findings: list[Finding] = []`, `schema_version` becomes
`"1.1"`. Without a proposal every Phase 1 value is byte-identical to today, `proposal` is `null`
and `findings` is `[]` (update `test_schemas.py` / `test_integration_feasibility.py` expected
keys and version; nothing else in those tests changes). With a proposal, `findings =
run_checks(pack, parsed, site_facts, proposal)` and the summary writer's user prompt gains a
"Findings" block (template writer: a fourth section "## Findings" is **not** added to Phase 1
summaries; instead the template lists findings inside "What you can build" as bullets, keeping
the three headings).

### 6.2 Plan-check jobs

```
POST /plancheck/jobs            multipart/form-data: file (PDF or DXF), address | apn (exactly one),
                                project_type? (ProjectType), include_summary? (default true)
  -> 202 {"job_id": "...", "status": "queued", "links": {"self": "/plancheck/jobs/{id}"}}
  errors: 400 {"detail":{"code":"unsupported_file_type","message":...}}   (by extension AND sniffed header, see 6.6; ezdxf writes "  0\r?\nSECTION" with leading spaces)
          413 {"detail":{"code":"upload_too_large","message":...}}
          422 validation (missing both address and apn, both given, bad project_type)
          401 {"detail":{"code":"unauthorized",...}}  (auth mode clerk)   402 {"detail":{"code":"payment_required",...}} (billing stripe, no credit)
GET  /plancheck/jobs/{id}       -> 200 JobStatus; 404 {"detail":{"code":"job_not_found"}}; 403 job_forbidden (another user's job in clerk mode)
GET  /plancheck/jobs/{id}/report.json  -> the PlanCheckReport (409 job_not_done when not done)
GET  /plancheck/jobs/{id}/report.pdf   -> application/pdf (409 job_not_done)
GET  /plancheck/jobs/{id}/sheets/{n}.png?w=<px>  -> image/png raster of page n (404 sheet_not_found); w resizes (max 2400)
GET  /plancheck/jobs/{id}/file  -> the uploaded file (application/pdf or image/vnd.dxf), Content-Disposition inline
GET  /plancheck/jobs?limit=20   -> {"jobs": [JobStatus...]} for the current user (anonymous in auth none)
```

```json
JobStatus = { "job_id": "...", "status": "queued|running|done|failed", "created_at": "...", "updated_at": "...",
  "progress": {"step": "ingest|classify|extract|feasibility|checks|markups|summary|render|done", "pct": 0-100, "message": "..."},
  "input": {"filename": "...", "content_type": "...", "size_bytes": 123, "address": "...", "apn": null, "project_type": "single_family"},
  "error": null | {"code": "parcel_not_found|geocode_failed|outside_city_of_la|extraction_failed|internal_error", "message": "..."},
  "report": null | PlanCheckReport,          // present only when status == done
  "links": {"self": "...", "json": "...", "pdf": "...", "file": "..."} }
```

`PlanCheckReport` is exactly the shape of `docs/dev/fixtures/plancheck_report.sample.json`:
`job_id, schema_version "2.0", kind "pre_check", disclaimer (PLANCHECK_DISCLAIMER, below),
generated_at, input, source {format, page_count, file_url, sha256}, feasibility (FeasibilityReport
1.1 built with the extracted proposal, so its findings equal the top-level findings), sheets[],
facts[] (ProposalFact), findings[] (Finding), markups[], commonly_cited[], summary
(SummarySection | null), stats, extraction, usage, links, warnings`. Pydantic models live in
`lapc_api/schemas.py` (`SheetInfo`, `Markup`, `PlanCheckReport`, `JobStatus`, `JobProgress`,
`JobError`, `PlanCheckInput`, `SourceInfo`, `ExtractionInfo`, `UsageInfo`, `ReportStats`); a test
loads the sample JSON and asserts `PlanCheckReport.model_validate(sample)` round-trips with the
same key set at every level.

```python
PLANCHECK_DISCLAIMER = ("Pre-check, not approval. Facts were extracted from the uploaded drawings by software and may be "
  "wrong or incomplete; zoning and hazard data come from public GIS layers and may be out of date. Final determinations "
  "are made by LADBS and Los Angeles City Planning. Nothing here is a permit, a clearance or a compliance finding.")
```

Report sub-models (pinned; the sample fixture has exactly these keys):

```python
class SheetInfo(BaseModel):
    page_index: int; sheet_number: str | None; title: str | None; kind: SheetKind
    width: float; height: float; coord_space: CoordSpace
    thumbnail_url: str; raster_url: str            # "/plancheck/jobs/{id}/sheets/{n}.png?w=240" and without ?w
    classification_confidence: float; classification_method: Literal["heuristic", "vision"]
class Markup(BaseModel):
    id: str                                        # "m-001" ...
    page_index: int
    kind: Literal["bbox", "polyline"]
    coords: list[float] | list[list[float]]        # bbox [x0,y0,x1,y1]; polyline [[x,y], ...] (closed: first == last)
    coord_space: CoordSpace
    color: str                                     # "#rrggbb"
    label: str                                     # <= 120 chars
    finding_id: str | None
    fact_key: str | None
    status: Literal["pass", "fail", "needs_info", "not_applicable", "fact"]
class ReportStats(BaseModel):   findings: dict[FindingStatus, int]; facts: dict[FactStatus, int]; sheets_by_kind: dict[str, int]
class ExtractionInfo(BaseModel): backend: str; vision_model: str | None; confidence_thresholds: dict[str, float]; pipeline_version: str; warnings: list[str]
class UsageInfo(BaseModel):     input_tokens: int = 0; output_tokens: int = 0; cost_usd: float = 0.0; model: str | None = None
class SourceInfo(BaseModel):    format: Literal["pdf", "dxf"]; page_count: int; file_url: str; sha256: str
class PlanCheckInput(BaseModel): filename: str; content_type: str; size_bytes: int; address: str | None; apn: str | None; project_type: ProjectType | None
```
`commonly_cited` items are `lapc_corrections.Correction` dumps (including `notes: null`);
`summary` is the Phase 1 `SummarySection`; `links` is `{"json", "pdf", "file"}`.

Markups (`lapc_api/services/markups.py`): `build_markups(facts, findings, sheets) -> list[Markup]`,
deterministic, ids `m-001...` in this order:
1. For every finding with `status != not_applicable`, in finding order: one `bbox` markup per
   source **with a bbox** of the finding's **primary fact** (`lapc_rules.primary_fact_key(rule)`,
   i.e. `fact_keys[0]`) that exists in the proposal (`ok` or `needs_info`), skipping the
   `raw_text == "property line"` source. Colour by status (`fail #dc2626`, `pass #16a34a`,
   `needs_info #d97706`), `finding_id` set, `fact_key` = primary key, `status` = finding status,
   label `"<fact label> <value or 'not read'> <unit> - <message up to the first '. '> (<citation.short()>)"`
   truncated to 120 chars.
2. Then, for every `ok` fact in `facts` order and each bbox source: the `"property line"` source
   becomes one `polyline` markup (`coords` = the bbox corners closed, `color #2563eb`, label
   `"Property line (site plan)"`, `finding_id null`, `fact_key "lot_area_sqft"`, `status "fact"`);
   every other source whose `(page_index, bbox)` was not drawn in step 1 or earlier in step 2
   becomes a `bbox` `fact` markup (`#2563eb`, label `"<fact label>: <raw_text>"`, `status "fact"`).
`not_applicable` findings get no markup; `needs_info` facts without a finding get none either.
Markup `coords` are in the sheet's `coord_space`. The sample fixture (12 markups: m-001..m-008
finding bboxes, m-009 property-line polyline, m-010..m-012 fact bboxes) is the oracle.

Pipeline (`lapc_api/jobs/pipeline.py`), one function, pure except for storage/db calls, called by
both runners:
```python
def run_pipeline(job_id: str, ctx: ReportContext, *, progress: Callable[[str, int, str], None]) -> PlanCheckReport:
    # 1 ingest   storage.get -> local temp path -> lapc_extract.extract_drawing_set(...)  (classify + extract inside)
    # 2 rasters  render_sheet_png per page at LAPC_RASTER_DPI -> storage key jobs/{id}/sheets/{n}.png (thumbnails on demand)
    # 3 feasibility  FeasibilityRequest(address|apn, proposal=Proposal(source="extraction", facts=...), include_summary=False) -> assemble_report (Phase 1) -> findings via run_checks (6.1)
    #               warnings += lot-area gap > 10 % between drawings and Assessor; "decided from site data only" per pass/fail finding with empty sheet_refs (principle 4)
    # 4 markups  build_markups
    # 5 commonly_cited  lapc_corrections.commonly_cited(TriggerFlags from report flags + findings)
    # 6 summary  PlanCheckSummaryWriter (6.4) unless include_summary false
    # 7 persist  report.json to storage and app.reports; usage row; progress("done", 100)
```
Errors from `lapc_geo` map to `JobError.code` as in Phase 1; any other exception ->
`extraction_failed` (from `lapc_extract`) or `internal_error`, stored on the job, job `failed`.

Runners (`lapc_api/jobs/runner.py`): `JobRunner` protocol `submit(job_id) -> None`.
`InlineRunner(ctx, max_workers=2)` uses a `ThreadPoolExecutor`; `CeleryRunner` calls
`run_plancheck_job.delay(job_id)`. `select_runner(settings, ctx)`. Celery (`celery_app.py`):
`celery_app = Celery("lapc", broker=REDIS_URL, backend=REDIS_URL)`, `task_acks_late=True`,
`worker_prefetch_multiplier=1`, `task_serializer="json"`. `tasks.py`: `@celery_app.task(bind=True,
name="lapc.plancheck.run", autoretry_for=(TransientJobError,), retry_backoff=True, max_retries=3)
def run_plancheck_job(self, job_id)`; idempotent: if the job row is `done` return early; if
`running` with a fresh heartbeat (< 10 min) return; otherwise mark `running` and run. The worker
process builds its own `ReportContext.from_settings(get_settings())` once (module-level lazy,
via `tasks.get_worker_context()`); `tasks.set_worker_context(ctx: ReportContext | None)` overrides
it (tests inject the TestClient's context so the in-process worker shares the SQLite file, the
storage dir and the fixture store). `celery_app.py` builds `celery_app` from `get_settings().redis_url`
at import; `configure_celery(redis_url: str) -> Celery` (re)points `broker_url`/`result_backend`
and is what the test calls with `redis://localhost:6379/1` before `start_worker`. Both runners
and the task call the same `pipeline.run_pipeline`; the task wraps it with
`JobsRepo.heartbeat(job_id)` every progress callback and `attempts += 1`.
Entrypoint: `celery -A lapc_api.jobs.celery_app worker --loglevel=info --concurrency=2`
(`make worker`). Celery-mode test (`@pytest.mark.redis`): `celery.contrib.testing.worker.
start_worker(celery_app, perform_ping_check=False, loglevel="warning")` against
`redis://localhost:6379/1` with the app in `LAPC_JOBS_MODE=celery`, upload a synthetic set, poll
until done within 120 s, assert the report equals (facts, findings, markups, stats) the inline-mode
report for the same file; skip with a clear reason when `redis.Redis.from_url(REDIS_URL).ping()`
fails (connection errors of any kind, 1 s socket timeout). `redis://localhost:1/0` must skip.

### 6.3 Application database (`lapc_api/db/`)

`connect(settings) -> AppDb`: probes Postgres with a 2 s timeout in `auto`, else SQLite (creates the
parent dir). `AppDb` wraps one connection factory with `dialect: Literal["postgres","sqlite"]`,
`execute(sql, params=())`, `fetchone`, `fetchall`, `transaction()`; SQL is written with `?`
placeholders and `{{S}}` schema prefix; the wrapper rewrites `?` -> `%s` and `{{S}}` -> `app.` for
Postgres and `{{S}}` -> `app_` for SQLite, and in DDL `{{JSON}}` -> `JSONB`/`TEXT`, `{{TS}}` ->
`TIMESTAMPTZ`/`TEXT`, `{{AUTOINC}}` -> `GENERATED ALWAYS AS IDENTITY`/`AUTOINCREMENT`,
`{{SCHEMA}}` -> the bare schema name (`app` or the test override). Index names are **never**
schema-qualified (Postgres rejects `CREATE INDEX app.x`; an index lives in its table's schema), so
they are written with a literal `app_` prefix that is unique in both dialects. JSON columns are
written as `json.dumps` strings and read back with `json.loads` (Postgres returns dicts already;
normalise). SQLite rules: one `sqlite3.connect(path, timeout=30, isolation_level=None,
check_same_thread=False)` per operation (or thread-local), `PRAGMA journal_mode=WAL` and
`PRAGMA busy_timeout=30000` at open, explicit `BEGIN IMMEDIATE`/`COMMIT` in `transaction()`; the
inline runner's worker thread and the request thread therefore never share a connection.
Postgres: `psycopg.connect(url, connect_timeout=2, autocommit=True)` per operation, explicit
transactions in `transaction()`. `python -m lapc_api.db migrate` applies `migrations/NNNN_*.sql`
in order (statements split on `;` at line end), recording them in `{{S}}schema_migrations(version,
applied_at)`; idempotent; the API lifespan runs `migrate` at startup (both modes).

```sql
-- 0001_app.sql
CREATE SCHEMA IF NOT EXISTS {{SCHEMA}};           -- postgres only (the runner drops this statement for sqlite)
CREATE TABLE IF NOT EXISTS {{S}}schema_migrations (version TEXT PRIMARY KEY, applied_at {{TS}} NOT NULL);
CREATE TABLE IF NOT EXISTS {{S}}accounts (user_id TEXT PRIMARY KEY, email TEXT, auth_mode TEXT NOT NULL,
  created_at {{TS}} NOT NULL, credits INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS {{S}}jobs (job_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, status TEXT NOT NULL,
  progress_step TEXT, progress_pct INTEGER NOT NULL DEFAULT 0, progress_message TEXT,
  input {{JSON}} NOT NULL, error {{JSON}}, storage_key TEXT NOT NULL, sha256 TEXT NOT NULL,
  created_at {{TS}} NOT NULL, updated_at {{TS}} NOT NULL, heartbeat_at {{TS}}, attempts INTEGER NOT NULL DEFAULT 0,
  credit_consumed INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS app_jobs_user_created ON {{S}}jobs (user_id, created_at);   -- index names are never schema-qualified
CREATE TABLE IF NOT EXISTS {{S}}reports (job_id TEXT PRIMARY KEY, schema_version TEXT NOT NULL, report {{JSON}} NOT NULL, created_at {{TS}} NOT NULL);
CREATE TABLE IF NOT EXISTS {{S}}usage_events (id INTEGER PRIMARY KEY {{AUTOINC}}, user_id TEXT NOT NULL, job_id TEXT, kind TEXT NOT NULL,
  model TEXT, input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0, cost_usd REAL NOT NULL DEFAULT 0,
  created_at {{TS}} NOT NULL);                    -- {{AUTOINC}} -> "GENERATED ALWAYS AS IDENTITY" / "AUTOINCREMENT"
CREATE TABLE IF NOT EXISTS {{S}}credit_ledger (id INTEGER PRIMARY KEY {{AUTOINC}}, user_id TEXT NOT NULL, delta INTEGER NOT NULL,
  reason TEXT NOT NULL, stripe_event_id TEXT, job_id TEXT, created_at {{TS}} NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS app_credit_ledger_event ON {{S}}credit_ledger (stripe_event_id);   -- webhook idempotency (NULLs are distinct in both dialects)
```
`repo.py`: `JobsRepo` (`create`, `get`, `list_for_user`, `set_status`, `set_progress`,
`heartbeat`, `set_error`, `save_report`, `get_report`), `AccountsRepo` (`get_or_create`,
`credits`, `add_credits(user_id, delta, reason, stripe_event_id=None)` returns False when the
event id already exists, `consume_credit(user_id, job_id) -> bool`, `refund_credit(job_id)`),
`UsageRepo.record(...)`. Tests run the whole repo suite twice: SQLite in `tmp_path` and
(`@pytest.mark.postgis`) Postgres with the schema name overridden to `app_test_<pid>` via
`AppDb(schema=...)` and dropped afterwards.

### 6.4 Plan-check summary writer (`lapc_api/agent/plancheck_summary.py`)

Same pattern as Phase 1 (`SummaryWriter` protocol, `ClaudeAgentPlanCheckSummaryWriter` when
`ANTHROPIC_API_KEY` is set, `TemplatePlanCheckSummaryWriter` otherwise; Claude failures fall back
to the template with a warning). In-process MCP server `lapc_plancheck` with read-only tools over
the report: `list_findings(status: str | None)`, `get_finding(finding_id)`, `get_fact(key)`,
`list_sheets()`, `explain_rule(rule_id)` (reuse `explain_rule_payload`). Sections: `## What the
drawings show`, `## Findings`, `## Next steps`; every numeric statement cites its section; never
"approved"/"compliant"; ends with `PLANCHECK_DISCLAIMER`; 180-320 words for the model. The
`ResultMessage.usage` (`input_tokens`, `output_tokens`, `cache_*`) and `total_cost_usd` are
returned alongside the text and recorded in `usage_events` (kind `summary`) and in
`PlanCheckReport.usage`; vision usage from the extraction backend is recorded as kind `vision`.
Tests monkeypatch `claude_agent_sdk.query` exactly as `test_summary_agent.py` does.

### 6.5 Printable PDFs (`lapc_api/pdf/`)

reportlab `SimpleDocTemplate`, letter portrait, `onFirstPage`/`onLaterPages` callback that draws
`"Pre-check, not approval. ..."` (the report's disclaimer, first sentence in bold) in the footer of
**every** page plus "page N of M" (use `reportlab.platypus` with a two-pass `NumberedCanvas`).
`render_feasibility_pdf(report: FeasibilityReport) -> bytes` (title, parcel/zoning table,
envelope table with citation column, flags, SB 9 / ADU, summary markdown rendered as paragraphs,
warnings). `render_plancheck_pdf(report: PlanCheckReport, sheet_png: Callable[[int], bytes]) ->
bytes` adds: findings table (status, rule, measured vs limit, citation, sheet refs), facts table
(value, confidence, method, sheet), one page per sheet that carries markups with the raster and
the markup rectangles drawn over it (scaled from `coord_space`), the "Commonly cited" list, the
summary. Tests open the bytes with `pypdf.PdfReader`, assert page count >= 2 and that every
page's extracted text contains "Pre-check, not approval".
`GET /feasibility/report.pdf?address=...|apn=...&include_summary=true|false` builds the Phase 1
report (via `build_report`) and streams the PDF (`Content-Disposition: inline; filename=
feasibility-<apn>.pdf`); the same 404 codes as `POST /feasibility`.

### 6.6 Storage (`lapc_api/storage/`)

```python
class StorageBackend(Protocol):
    name: str
    def put_bytes(self, key: str, data: bytes, content_type: str) -> None
    def put_file(self, key: str, path: Path, content_type: str) -> None
    def get_bytes(self, key: str) -> bytes            # raises StorageKeyError
    def exists(self, key: str) -> bool
    def delete_prefix(self, prefix: str) -> int
    def local_path(self, key: str) -> Path            # LocalStorage: the file; S3Storage: downloads to a cache dir and returns it
class LocalStorage(root: Path)           # keys map to root / key; parent dirs created; writes are atomic (tmp + rename)
class S3Storage(bucket, prefix, region, endpoint_url=None, client=None)   # boto3 client injectable; tests use botocore.stub.Stubber
def get_storage(settings) -> StorageBackend
```
Keys: `jobs/{job_id}/source.{pdf|dxf}`, `jobs/{job_id}/sheets/{n}.png`,
`jobs/{job_id}/report.json`, `jobs/{job_id}/report.pdf`. Upload sniffing (`sniff_format(head:
bytes) -> Literal["pdf","dxf"] | None` in `services/plancheck.py`): `head.startswith(b"%PDF-")`
-> pdf; `re.match(rb"\s*(0|999)\r?\n", head)` (ezdxf writes group codes right-justified, i.e.
`b"  0\nSECTION"`; `999` is a comment line) -> dxf; else `None` -> `400 unsupported_file_type`.
The extension must agree with the sniffed format (`.pdf` <-> pdf, `.dxf` <-> dxf); `.dwg` -> 400.

### 6.7 Auth, billing, observability

`auth.py`: `CurrentUser(user_id: str, email: str | None, auth_mode: str)`; dependency
`get_current_user(request) -> CurrentUser`; mode `none` -> `anonymous`; mode `clerk` ->
`ClerkVerifier(jwks_url, issuer, audience, http_client: httpx.Client)` fetches the JWKS once
(cached, refreshed on unknown `kid`), picks the key by `kid`, `jwt.decode(token, key,
algorithms=["RS256"], issuer=..., audience=..., options={"require": ["exp","iat","sub"]})`;
any failure -> `401 unauthorized`. Tests: generate an RSA key with `cryptography`, build a JWKS
from its public numbers (`jwt.algorithms.RSAAlgorithm.to_jwk`), serve it via
`httpx.MockTransport`, sign tokens with `jwt.encode(..., algorithm="RS256", headers={"kid": ...})`;
cover valid, expired, wrong issuer, unknown kid, missing header. `GET /me -> {"user_id",
"email", "auth_mode", "billing_mode", "credits": int | null}`.

`billing.py`: `POST /billing/checkout -> {"checkout_url", "session_id"}` (`stripe.checkout.
Session.create(mode="payment", line_items=[{price: STRIPE_PRICE_ID, quantity: 1}],
success_url, cancel_url, client_reference_id=user_id, metadata={"user_id": ...})`, monkeypatched in
tests; `404 billing_disabled` when mode off). `POST /billing/webhook`: raw body +
`Stripe-Signature` -> `stripe.Webhook.construct_event(payload, sig, STRIPE_WEBHOOK_SECRET)`; on
`checkout.session.completed` -> `add_credits(user_id from client_reference_id, LAPC_CREDITS_PER_
CHECKOUT, "checkout", stripe_event_id=event.id)`; duplicate event id -> 200 `{"received": true,
"duplicate": true}`; bad signature -> `400 invalid_signature`. Tests build the signature locally:
`t = int(time.time()); sig = hmac.new(secret, f"{t}.{payload}".encode(), sha256).hexdigest();
header = f"t={t},v1={sig}"`. In `stripe` mode `POST /plancheck/jobs` consumes one credit inside
the job-creation transaction (402 when none) and refunds it if the job fails.

`observability.py`: `init_observability(settings)` -> `sentry_sdk.init(dsn=..., traces_sample_rate=0.1,
send_default_pii=False)` only when `SENTRY_DSN`; `get_langfuse()` returns a client when keys are
set and `langfuse` imports, else `NullTracer` with the same `trace/span/end` methods; both are
no-ops in tests (assert no network is attempted by monkeypatching `sentry_sdk.init`).

### 6.8 CLI and dev

`python -m lapc_api.db migrate [--url ... | --sqlite path]`; `python -m lapc_api.plancheck <file.pdf> --address "..." [--project-type ...] [--out report.json]`
runs the pipeline inline without the HTTP layer (used by the smoke procedure). `make dev-lite`
must work with zero new env vars: `LAPC_JOBS_MODE=inline`, `LAPC_APP_DB=auto` -> SQLite,
`LAPC_STORAGE=local`, `LAPC_VISION_BACKEND=auto` -> deterministic.

## 7. Web (`apps/web`, package `web`)

Only the `web` builder runs `pnpm add` / `pnpm install`. New dependency: `pdfjs-dist` (6.x; verify
the version with `pnpm view pdfjs-dist version`). No `next/font/google`. shadcn components not yet
checked in (e.g. `progress`, `select`, `label`, `scroll-area`, `dialog`, `toggle-group`) come from
`https://raw.githubusercontent.com/shadcn-ui/ui/main/apps/v4/registry/new-york-v4/ui/<name>.tsx`
(imports use the `radix-ui` monopackage like `components/ui/tabs.tsx`).

Types in `lib/plancheck.ts` mirror section 6 field for field (`SheetRef`, `ProposalFact`,
`Finding`, `Markup`, `SheetInfo`, `PlanCheckReport`, `JobStatus`, `Correction`, `MeResponse`);
`lib/api.ts` gains `FeasibilityReport.proposal | findings`, `createPlanCheckJob(formData)`,
`fetchJob(id)`, `fetchJobs()`, `fetchMe()`, `createCheckout()`, `jobSheetPngUrl(id, n, w?)`,
`jobFileUrl(id)`, `jobReportPdfUrl(id)`, `jobReportJsonUrl(id)`, `feasibilityPdfUrl(params)`,
`absoluteApiUrl(pathOrUrl)` (prefixes `apiBase()` to the root-relative `links.*`, `thumbnail_url`,
`raster_url`, `source.file_url` values the API returns; absolute URLs pass through), and sends
`Authorization: Bearer` from `getAuthToken()` when `NEXT_PUBLIC_AUTH_MODE=clerk` (`lib/auth.ts`
reads the token from `window.Clerk?.session?.getToken()` when the Clerk script is present, else
from `localStorage["lapc_dev_token"]`; the Clerk JS SDK itself is **not** installed here and this
is documented as unverified).

Pages and components:

* `/plancheck` (`app/plancheck/page.tsx` + `PlanCheckUploadClient.tsx`): drag-drop/choose file
  (accept `.pdf,.dxf`, client-side size check against `NEXT_PUBLIC_UPLOAD_MAX_MB` default 60),
  address or APN input (reuse `AddressForm` pieces), project-type select, submit ->
  `router.push("/plancheck/<id>")`. Shows the credits badge / "Buy credits" and a 402 explanation
  only when `NEXT_PUBLIC_BILLING_MODE=stripe`; the account menu only when `NEXT_PUBLIC_AUTH_MODE=clerk`.
* `/plancheck/[id]` (`app/plancheck/[id]/page.tsx` + `PlanCheckJobClient.tsx`): polls `GET
  /plancheck/jobs/{id}` with the state machine in `lib/polling.ts` (`nextDelay(attempt)`: 1 s, 1 s,
  2 s, 3 s, 5 s cap; stops on `done|failed`; `max 10 min` then `timed_out`; pauses when the tab is
  hidden), progress bar with step label; when done renders `PlanCheckReportView`:
  * `SheetViewer` (client-only, `dynamic(() => import(...), { ssr: false })`): PDF.js renders page
    `n` of `jobFileUrl` into a canvas when `source.format === "pdf"`, otherwise an `<img>` of
    `raster_url`; an absolutely positioned SVG overlay draws `markups` for that page using
    `lib/markups.ts` `toViewport(markup, sheet, renderedWidth, renderedHeight)` (scale =
    rendered / sheet.width; y axis already top-left in both spaces; polyline -> `points`);
    sheet tabs (number + kind badge) and a thumbnail strip (`thumbnail_url`); zoom 50-200 %;
    hovering/clicking a markup highlights it and the finding; `?sheet=n&finding=f-003` deep link;
    without `?sheet=` the viewer opens on the page with the most markups (ties -> lowest page).
    Every markup element carries `data-markup="<id>" data-finding="<finding_id or ''>"
    data-status="<status>" data-highlighted="true|false"`; finding rows carry
    `data-finding-row="<finding_id>" data-status="<status>"`.
  * `FindingsPanel`: filter chips by status with counts (`lib/findings.ts` `groupFindings`,
    `countByStatus`, `sortFindings` (fail, needs_info, pass, not_applicable, then rule id)), each
    row: status badge, title, measured vs limit with unit, message, `CitationChip`, sheet refs as
    buttons -> `onJump(page_index, finding_id)` selects the sheet and highlights the markup.
  * `FactsPanel`: table of facts with value/unit, confidence bar, method, sheet; `needs_info` rows
    show the note ("below threshold", "not found") and are marked "needs info - not guessed".
  * `CommonlyCitedPanel`: "Commonly cited for projects like this" with citation chips and the note
    "These are not findings." ; `SummaryCard` reused; `ReportActions` extended with "Download
    report.pdf", "Download report.json", "Print".
  * The Phase 1 `ReportView` is rendered below in a collapsed "Site feasibility" section.
  * Disclaimer banner top and bottom (PLANCHECK text from the report).
* `/report/print?address=|apn=`: print-optimised feasibility view (no map, no header/footer
  chrome, tables only, disclaimer at top and bottom, `@media print` page breaks) with a "Save as
  PDF (server)" link to `feasibilityPdfUrl`. `/report` gets a "Print view" link.
* `SiteHeader` gains "Plan check".

vitest (`lib/__tests__/`): `markups.test.ts` (bbox and polyline transforms, both coord spaces,
rounding, degenerate zero-size sheet), `findings.test.ts` (grouping, counts, sorting, filter),
`polling.test.ts` (delays, terminal states, timeout, hidden-tab pause), `plancheck.test.ts`
(the sample JSON fixture type-checks via a typed import and `summariseStats`). Target >= 30 tests.
`pnpm typecheck && pnpm lint && pnpm test && pnpm build` must pass.

End-to-end (`apps/web/e2e/plancheck.e2e.mjs`, plain node + Playwright, not part of `pnpm test`):
expects API on `http://localhost:8000` (inline mode, fixtures) and web on `http://localhost:3000`;
generates a synthetic set with `python -m lapc_extract.synth --out /tmp/lapc-e2e --count-per-type 1`,
uploads `single_family_01.pdf` with the Getty House address through the UI, waits for `done`,
asserts the canvas has non-blank pixels, `svg [data-markup]` count >= 3 on the initially shown
sheet (the one with the most markups), clicking the first `[data-finding-row][data-status="fail"]`
switches to its sheet and its markup has `data-highlighted="true"`, the disclaimer text appears
twice, the "Download report.pdf" link href ends with `/report.pdf`; saves screenshots to
`apps/web/e2e/screenshots/{upload,report,sheet}.png`. The API for the e2e run is started with
`LAPC_APP_DB=sqlite` explicitly (Postgres may be up on the machine; `auto` would pick it).
Document the exact run commands in `apps/web/README.md`.

## 8. Infra and docs (package `infra`)

* `docker-compose.yml`: `worker` service in the `full` profile (`command: celery -A lapc_api.jobs.celery_app worker --loglevel=info`,
  same image/env as `api`, `LAPC_JOBS_MODE=celery`, volume for `LAPC_STORAGE_DIR`), `api` gets
  `LAPC_JOBS_MODE=celery`, `REDIS_URL`, `LAPC_STORAGE_DIR=/app/data/uploads`. Validate with
  `python -c "import yaml; yaml.safe_load(open('docker-compose.yml'))"` (no Docker here).
* `Makefile`: `worker`, `synth`, `benchmark`, `migrate`, `e2e` targets; `dev-lite` unchanged in
  spirit (inline jobs, SQLite, local storage); `test-py` unchanged.
* `.env.example`: every variable of section 2 with its default and mode comments; `apps/web/.env.example` is web's.
* `.github/workflows/ci.yml`: Redis service (`redis:7-alpine` with a health check) added to the
  python job and `REDIS_URL=redis://localhost:6379/0`; `pnpm` job unchanged; the e2e script is
  **not** run in CI (documented).
* `.gitignore`: already has `data/uploads/`, `data/*.sqlite3`, `benchmarks/{synthetic,real,reports}/`.
* `docs/EXTRACTION.md`: pipeline, confidence policy (copy from section 4), how to add a fact type
  (vocabulary entry in `lapc_rules.findings.FACT_KEYS`, extractor function, threshold, synth
  ground truth, benchmark column, web label), benchmark procedure and the recorded numbers from
  the `extract` report, limits (no OCR/north arrow/scale bar, DXF only), adding real sets.
* `docs/ARCHITECTURE.md`: Phase 2 sections (jobs, storage, app DB, auth, billing, PDFs, viewer,
  corrections), updated diagram, testing table and env table; `docs/ROADMAP.md` Phase 2 status
  -> "built; benchmark on real sets pending"; `README.md` quickstart for `/plancheck`, the new
  make targets and configuration rows; `CONTRIBUTING.md` adds "adding a fact type" and "adding a
  correction" pointers. Everything unverifiable here (Docker images, Clerk, Stripe live, S3,
  Sentry, Langfuse, Claude vision, real benchmark sets) is listed in a "Not verified in the build
  environment" table with the exact developer command.

## 9. What cannot be verified here and the exact developer command

| item | why | command on a developer machine |
|---|---|---|
| Claude vision backend | no Anthropic access, no key | `LAPC_LIVE=1 ANTHROPIC_API_KEY=... .venv/bin/pytest packages/extract -q -m live` then `python -m lapc_extract.benchmark --sets benchmarks/synthetic --backend claude` |
| Claude plan-check summary | same | `LAPC_LIVE=1 ANTHROPIC_API_KEY=... .venv/bin/pytest apps/api -q -m live` |
| Stripe checkout + webhook | Stripe blocked | `stripe listen --forward-to localhost:8000/billing/webhook` with `LAPC_BILLING_MODE=stripe STRIPE_*` set, then buy a credit and run a job |
| Clerk JWT verification | Clerk blocked; Clerk JS not installed in web | `LAPC_AUTH_MODE=clerk CLERK_JWKS_URL=... CLERK_ISSUER=...` and a real session token against `GET /me` |
| S3 storage | no AWS | `LAPC_STORAGE=s3 LAPC_S3_BUCKET=... python -m lapc_api.plancheck <set.pdf> --address ...` |
| Sentry / Langfuse | blocked | set `SENTRY_DSN` / `LANGFUSE_*`, trigger a job, check both dashboards |
| Docker images, compose `full` profile, `worker` service | no Docker daemon | `docker compose --profile full up --build` |
| Real LADBS benchmark sets | not available | `python -m lapc_extract.benchmark --sets benchmarks/synthetic --real benchmarks/real` after adding anonymised sets per `benchmarks/README.md` |
| Correction model on real letters | no letters | `python -m lapc_corrections.training ingest --in <letters>/ && ... fit && ... evaluate` |
| LAMC citations in the curated corrections | American Legal blocked | review each row against the published LAMC text and set `review_status: verified` with the ordinance in `notes` |

## 10. Definition of done per package

* **rules**: `run_checks` + models exported; `CHECK_FACT_KEYS` covers every registered check; new
  check branches tested (pass/fail/needs_info/not_applicable); every finding carries rule_id,
  citation, sheet_refs, fact_keys; the sample fixture's nine findings are reproduced exactly
  (section 3 "Value oracle"); CLI `check` (with `--lot-width/--lot-depth` like `envelope`);
  >= 40 new tests; all existing tests green (475 passed + 1 live skip with Postgres up); ruff clean.
* **extract**: PDF and DXF ingestion; classification; deterministic facts for every key in the
  table; dimension parser (>= 30 cases); backends with a fake-client test for the Claude path;
  synth generator for 4 project types (+DXF, perturbations, sidecars); benchmark harness and
  report; numbers recorded; `benchmarks/README.md`; >= 90 tests; ruff clean.
* **corrections**: table with >= 40 cited rows, loader validation, `commonly_cited` ordering
  tests, training scaffold runs end to end on the synthetic sample with the pure-python model
  (and with sklearn when present); >= 30 tests; ruff clean.
* **api**: every route in section 6 with the listed error codes; sample JSON validates; inline
  and Celery runners (Celery test skips cleanly without Redis, passes with it); SQLite and
  Postgres app DB; local and stubbed S3 storage; auth none/clerk; billing off/stripe with a
  locally signed webhook; PDFs with the disclaimer on every page; `GET /feasibility/report.pdf`;
  observability no-ops; `python -m lapc_api.plancheck` CLI; >= 110 new tests; all existing tests
  green (with the two documented assertion updates); ruff clean.
* **web**: pages and components of section 7; vitest >= 30; typecheck/lint/test/build green; the
  e2e script passes against the inline API and leaves screenshots.
* **infra**: compose/Makefile/CI/.env.example/docs updated; `docs/EXTRACTION.md` with the real
  benchmark numbers; the unverified table; `yaml.safe_load` passes on compose and CI files;
  `make -n worker synth benchmark migrate e2e` prints sensible commands.

## 11. Integration notes (recorded by the integrator, 2026-11-04)

Where the code as built differs from the wording above, the code and the canonical fixture win;
these notes record the differences so nobody "fixes" the code back to the stale sentence.

* **Section 3, value oracle `sheet_refs` lengths.** The sentence lists `1, 2, 2, 2, 2, 2, 3, 2, 1`
  (it counts facts-with-sources). The fixture and the dedup rule in the same paragraph (the lot-area
  "property line" source counts) give `2, 3, 2, 2, 2, 3, 3, 2, 1`; `run_checks` reproduces the
  fixture byte-for-byte and `packages/rules/tests/test_findings.py` pins those counts.
* **Section 6.1, `FeasibilityReport.proposal`.** It is the compact `ProposalSummary`
  `{project_type, source, facts: {key: {value, unit, confidence, status}}}` exactly as the fixture
  carries it, not a full `lapc_rules.Proposal`; the full `ProposalFact` rows are
  `PlanCheckReport.facts`. `apps/web/lib/plancheck.ts` types `Proposal.facts` accordingly.
* **Section 6.2, `JobProgress.step`.** Also `queued` (before the pipeline starts) and `failed`
  (after an error); the web `JobStep` type and `JOB_STEP_LABELS` include both.
* **Section 8, worker command.** `docker-compose.yml`, `make worker` and the `celery_app.py`
  docstring use `--concurrency=2`.
* **Section 1, `lapc_extract/models.py` fallback.** Deleted after `uv sync`; `lapc_extract`
  imports the shared types from `lapc_rules.findings` unconditionally
  (`packages/extract/tests/test_models_reexport.py`).
* **Section 5, `training/` layout.** `training/common.py` (records + JSONL IO) and
  `training/evaluate.py` exist in addition to the listed modules; `TriggerFlags` fields have
  defaults (`False` / `None` / `[]`).
* **Section 4, extra facts.** Extraction also emits `roof_slope_pct` and `units_by_habitable_rooms`
  when the sheets state them; both are `FACT_KEYS` entries, so `run_checks` consumes them directly.
* **Section 7, "disclaimer appears twice".** Implemented as two `[role=alert]` banners containing
  the disclaimer; the plan-check summary quotes the disclaimer as its last paragraph, so a plain
  text count on the page is three.
* **Synthetic sidecars with `--dxf`.** The DXF twin shares the PDF's `<name>.truth.json`
  (8 sets -> 8 PDFs, 8 DXFs, 8 sidecars), as section 4 says.
