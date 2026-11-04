# Roadmap

Six phases. Each one ships a product an applicant will pay for on its own, and each one keeps the
same rule: the LLM extracts and explains, deterministic versioned rules decide, and the output is a
**pre-check, not approval**. Final determinations are always made by LADBS and Los Angeles City
Planning; ePlanLA submission is done by a licensed professional, never automated.

Customers in order: applicants (architects, ADU builders, permit expediters) in the City of Los
Angeles; then other California cities; then cities that have no AI plan-review tool, as a reviewer
portal.

| phase | name | status |
|---|---|---|
| 1 | Site feasibility ("what can I build here?") | **built**; GIS URLs and fixture values still to be verified from a connected machine |
| 2 | PDF plan pre-check, LA residential zoning, sheet markups | **built - synthetic benchmark offline; real-set benchmark pending** |
| 3 | Building code checks (CBC / Title 24) | gated on an ICC licence |
| 4 | Correction-response writer, submittal package builder, permit tracking | planned |
| 5 | IFC/BIM, 3D massing, generative design | planned |
| 6 | Government reviewer portal, multi-city engine | planned |

## Phase 1 - Site feasibility

**Scope.** Address or APN in; parcel, zoning envelope, overlays and hazards, SB 9 and ADU
allowances, Claude-written summary with LAMC citations out. City of Los Angeles, residential zones
(R1 family, RS, RE, RA, RD, R2, R3), LAMC Chapter 1 zoning.

**Deliverables.**

* `lapc_rules`: `la_city_residential_zoning` pack v2025.1, zone-string parser, envelope builder,
  SB 9 / ADU logic, check-function registry (the Phase 2 hook), CLI, unit tests per zone, check and
  citation.
* `lapc_geo`: catalogue of 22 GIS layers, ArcGIS loaders into PostGIS, GeoJSON fixture store,
  Census / Nominatim / fixture geocoders, `make seed`, `make record-fixtures`.
* `lapc_api`: `POST /feasibility`, `GET /rules/{zone}`, `GET /datasets`, `GET /health`; Claude Agent
  SDK summary with template fallback.
* `apps/web`: address form, map, envelope table, flags, SB 9 / ADU cards, summary, JSON download.
* `make dev` one-command developer workflow, Docker images, CI, these docs.

**Exit criteria.** The three fixture addresses produce the expected zone and flags offline; a seeded
PostGIS answers any City of LA address; every rule has a citation; rule numbers verified against the
published LAMC text (`review_status: verified`) before anyone relies on them.

**Open now.**

* Catalogue service URLs and fixture expected values are unverified from the build environment;
  `python -m lapc_geo.catalog --verify --discover` and `make record-fixtures` must be run from a
  developer machine.
* Rule numbers were entered from knowledge of the code; the verification pass against American Legal
  Publishing is the first authoring task (see `docs/RULES_AUTHORING.md`).
* LAMC Chapter 1A (the new zoning code being phased in by community plan) is out of scope until a
  community plan that uses it is adopted for a residential area we cover.

## Phase 2 - PDF plan pre-check for LA residential zoning

**Status: built - synthetic benchmark offline; real-set benchmark pending.** Every package below
is in the repository with its tests green offline; the deterministic extraction benchmark on the
synthetic corpus is recorded in `docs/EXTRACTION.md` section 7. What could not be verified in the
build environment is listed, with the developer command for each item, in `docs/VERIFICATION.md`.

**Scope.** Upload a drawing set (PDF, or DXF via ezdxf; DWG must be converted to DXF first) for a
single-family, duplex, small multifamily or ADU project in the City of Los Angeles. Extract the
project facts (lot, building footprint, height, setbacks, floor area, parking, open space, stories,
units, ADU), run the deterministic checks from `lapc_rules` against them, and return findings tied
to LAMC sections **and to sheet references**, with Bluebeam-style markups on the sheets.

**Deliverables (as built).**

* Extraction pipeline (`packages/extract`, `lapc_extract`): PyMuPDF for text spans and vector
  paths, ezdxf for DXF, an architectural dimension-string parser, deterministic title-block sheet
  classification and one text-layer extractor per fact. Claude vision (Anthropic Messages API with
  image blocks and structured JSON output) is **optional**: used only when `ANTHROPIC_API_KEY` is
  set, it proposes facts with confidences, falls back per sheet to the deterministic heuristics on
  any API failure, and never decides anything; the deterministic backend is the default. No OpenCV
  is used; north arrow / scale bar detection and scale inference are out of scope. Every extracted
  fact carries a confidence and a sheet/page reference (bbox); below its threshold a fact is
  `needs_info`, never a guess. Synthetic set generator and benchmark harness
  (`make synth`, `make benchmark`).
* `lapc_rules.findings`: `Proposal` / `ProposalFact` / `Finding` / `run_checks`; `proposal` on
  `POST /feasibility` populated (schema 1.1); a finding per applicable rule
  (`pass` / `fail` / `needs_info` / `not_applicable`) with measured vs limit, `rule_id`, LAMC /
  Gov. Code citation, `fact_keys` and `sheet_refs`. ADU `not_applicable` when no ADU is drawn;
  height `needs_info` when the datum is unknown; covered-parking check.
* `lapc_api`: `POST /plancheck/jobs` and the job, report, PDF, sheet-raster and file routes;
  inline runner (thread pool, dev-lite) and Celery runner on Redis (`make worker`, compose
  `worker`); application database in Postgres (`app` schema) or SQLite with one SQL dialect
  rewriter and migrations; local-disk or S3 storage; Clerk JWT auth (`none` / `clerk`); Stripe
  credits (`off` / `stripe`, locally signed webhook in tests); Sentry / Langfuse hooks that are
  no-ops when unconfigured; reportlab PDFs (feasibility and plan check) with "Pre-check, not
  approval" in the footer of every page; `python -m lapc_api.plancheck` CLI.
* Web (`apps/web`): `/plancheck` upload, `/plancheck/{id}` job page with the PDF.js sheet viewer
  and SVG markups, findings panel linked to sheets, facts panel, "Commonly cited" panel, report
  PDF / JSON downloads; `/report/print` printable feasibility view and `GET
  /feasibility/report.pdf` (the shareable address report). Browser end-to-end script with
  screenshots (`make e2e`).
* Correction prediction (`packages/corrections`, `lapc_corrections`): a curated, cited table of
  65 commonly issued zoning corrections (all `needs_verification`) selected deterministically by
  project type, overlays and failed / needs_info categories, plus a training scaffold (ingest ->
  normalise -> label -> fit -> evaluate) for anonymised letters with a pure-python frequency model
  (scikit-learn optional). Shown as "Commonly cited for projects like this", never as a finding.

**Exit criteria.** On a benchmark set of real submitted drawing sets with their actual LADBS
corrections, the zoning findings reach an agreed precision/recall; no finding is emitted without a
rule id, citation and sheet reference. The synthetic half is met (deterministic backend, seed 7:
unperturbed fact recall 1.000, findings status accuracy 1.000, illegible facts -> `needs_info`
1.000; see `docs/EXTRACTION.md`); the real half is open.

**Open.**

* **Real benchmark data**: anonymised drawing sets with their LADBS correction letters from design
  partners or consenting applicants (ePlanLA downloads by hand, never automated), added per
  `benchmarks/README.md`; the real-set section of the benchmark report is empty until then.
* **Threshold tuning**: the per-fact confidence thresholds were set from the contract and checked
  on synthetic sets only; tune them on real sets without letting any illegible fact become a
  value.
* **Clerk / Stripe live verification**, plus S3, Sentry, Langfuse, the Claude vision and summary
  paths and the Docker images: see `docs/VERIFICATION.md` for the commands.
* **Citations**: the 65 correction rows and the rule pack numbers are `needs_verification` until
  compared with the published LAMC text.

## Phase 3 - Building code (gated on an ICC licence)

**Scope.** Extend the deterministic checks to the California Building Code / California Residential
Code (Title 24, derived from the ICC model codes) for the same residential project types: egress,
light and ventilation, stair and guard geometry, fire separation, energy and accessibility items that
are checkable from drawings.

**Hard gate.** Building code text is copyrighted. No CBC/CRC/ICC text, tables or derived rule packs
are written into this repository until an ICC Code Connect (or equivalent) licence is executed and
its redistribution terms are understood. Until then the engine ships zoning only.

**Deliverables.** `la_city_building_code` and `california_residential_code` packs under the licence
terms; code-edition versioning (2022 vs 2025 CBC, LA amendments); the rule-authoring assistant
(Claude drafts a YAML rule from a code section, a human verifies and sets `review_status`).

**Open.** ICC licence scope and price; whether licensed text may be shown to end users inside
findings or only cited by section; LADBS local amendments and how they are published.

## Phase 4 - Correction-response writer, package builder, permit tracking

**Scope.** Everything around the submittal that is not the drawings.

**Deliverables.**

* Correction-response writer: given an LADBS correction letter and the drawing set, draft the
  itemised response letter (what changed, where, on which sheet), each item tied to the finding and
  the code section; a licensed professional reviews and signs.
* Submittal package builder: the checklist of clearances a project needs (Fire, Sanitation, Bureau
  of Engineering, LADOT, Urban Forestry, Housing, Grading) derived deterministically from the
  feasibility flags and project type, with each department's forms and requirements linked. The
  package is assembled for a human to submit through ePlanLA; submission itself is never automated.
* Permit status tracking: ingest publicly available permit status (LADBS permit and inspection
  records) for the user's projects and notify on changes.
* Fee and timeline estimator from published fee schedules and observed review durations, labelled as
  an estimate.
* "Ask the code" chat: retrieval over the LAMC (pgvector) with mandatory section citations for every
  answer, and a visible "not legal advice, not a determination" note.

**Open.** Which LADBS status feeds are available under terms that permit polling; what review-duration
data can be published.

## Phase 5 - IFC/BIM, 3D, generative design

**Scope.** Native model input and visual output.

**Deliverables.**

* IFC import with IfcOpenShell: run the same checks against model geometry (heights, setbacks, floor
  areas, unit counts) instead of extracted drawing facts.
* 3D massing of the envelope on the parcel (three.js / That Open Engine), deck.gl layers on the map
  for overlays and hazards.
* Generative design: enumerate massing options that satisfy the deterministic envelope (height,
  setbacks, RFA, parking, open space) and rank them; outputs are starting points, not designs.
* Revit and IFC authoring-tool plugins that run the pre-check from inside the modelling tool.

**Open.** Which IFC schema versions and MVDs to support first; how much geometry cleanup real models
need before checks are reliable.

## Phase 6 - Government reviewer portal and multi-city engine

**Scope.** Sell to cities without an AI plan-review tool: a reviewer-facing view of the same reports,
and a rules engine that carries more than one jurisdiction.

**Deliverables.**

* Multi-city engine: rule packs keyed by jurisdiction, code edition and effective date; GIS catalogue
  per city; a shared check library. Adding a city is YAML plus catalogue entries plus verification.
* Reviewer portal: queue of submitted pre-checks, side-by-side findings and sheets, reviewer
  annotations, export of a correction letter draft. The reviewer decides; the tool never issues the
  determination.
* Audit trail: every finding traceable to a pack version and a data vintage; reproducible reports.

**Open.** Procurement paths for city software; data-residency and records-retention requirements for
government customers; whether cities will accept a vendor-maintained rule corpus or require their own
authoring.

## Cross-cutting open questions

1. **ICC licence.** Scope, cost and redistribution terms for CBC/CRC text. Blocks Phase 3; nothing
   building-code related is written before it is signed.
2. **Geocoder choice.** The US Census geocoder is free but interpolates along street segments and may
   land on the neighbouring parcel on wide lots; Nominatim is for development only under its usage
   policy. Production needs a paid geocoder (Esri, Google, Mapbox, Geocodio) or LA County's own
   locator, chosen on accuracy for LA addresses, terms and cost per request.
3. **Parcel data terms.** LA County Assessor parcels are catalogued as `runtime_only`: queried at
   request time, never re-published in bulk. The exact wording of the County eGIS and GeoHub terms
   must be confirmed on a connected machine before any customer-facing use, and attribution shown
   where required.
4. **Rule verification cadence.** Who verifies each rule against the published code, how often packs
   are re-checked against LAMC amendments, and how a verified pack is signed off.
5. **Model cost per report.** Phase 1 is one short agent run on an Opus-class model; Phase 2 adds
   vision over every sheet. Sonnet for extraction and bulk steps, Opus for narrative, with per-report
   token budgets tracked in Langfuse.
6. **Liability and copy.** Every surface says "pre-check, not approval". Terms of service and
   professional-of-record language need review before paid launch.
