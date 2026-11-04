# Drawing-set extraction (Phase 2)

How la-plancheck reads a drawing set (PDF or DXF), turns it into facts with confidences and sheet
references, and measures how well it does that. The package is `packages/extract`
(`lapc_extract`); its interfaces are pinned in `docs/dev/PHASE2_CONTRACTS.md` section 4.

Two rules shape everything below:

* **The LLM extracts and explains; deterministic versioned rules decide.** Extraction only reads.
  Every finding comes from `lapc_rules.run_checks` over the versioned YAML pack, with an LAMC /
  Gov. Code citation, and the output is a **pre-check, not approval**. No code path, prompt,
  template or label says a project is approved or compliant.
* **Below the threshold a fact is `needs_info`, never guessed.** A fact the pipeline cannot read
  with enough confidence is reported as missing information, and the check that reads it reports
  `needs_info` rather than a value.

Related: Phase 3 (building code) is a licence-gated scaffold; no CBC/CRC/ICC text appears in this
repository. ePlanLA submission is never automated and ZIMAS is never scraped; extraction reads the
applicant's own drawings only.

## 1. Pipeline

One job (`lapc_api.jobs.pipeline.run_pipeline`) runs these steps; the progress step names are the
ones `GET /plancheck/jobs/{id}` reports.

```
upload (PDF | DXF)
  |
  1. ingest        lapc_extract.ingest -> DrawingSet: per page, text spans (PyMuPDF get_text("dict")) and
  |                vector paths (get_drawings()); DXF via ezdxf (TEXT/MTEXT/DIMENSION, LINE/LWPOLYLINE/
  |                POLYLINE/CIRCLE) mapped to a 1600 px wide raster_px space; sha256 of the file.
  |                A page with no text layer adds the warning
  |                "page N has no text layer; scanned sets need the vision backend".
  2. classify      classify_sheets: title-block regexes (bottom-right 30 % x 20 % of the page, else the
  |                whole page) for sheet-number families and title keywords -> site_plan / floor_plan /
  |                elevation / section / title / area_table / other, confidence ladder
  |                0.98 / 0.95 / 0.70 / 0.50 / 0.20; a vision backend is consulted only below 0.70.
  3. extract       extract_facts: one extractor per fact key (section 2), candidates merged with the
  |                confidence formula (section 3), thresholds applied -> list[ProposalFact]
  |                (`ExtractedFact` is `lapc_rules.ProposalFact`; no translation layer).
  4. rasters       render_sheet_png per page at LAPC_RASTER_DPI -> storage jobs/{id}/sheets/{n}.png
  |                (PyMuPDF pixmap for PDF, Pillow for DXF); thumbnails are resized on demand (?w=).
  5. feasibility   Phase 1 assemble_report for the address / APN with the extracted Proposal
  |                (source "extraction"); site facts (Assessor lot area, hillside, HPOZ, transit ...)
  |                come from the GIS store, never from the drawings; a > 10 % gap between the drawings'
  |                lot area and the Assessor's is a warning.
  6. run_checks    lapc_rules.run_checks(pack, parsed_zone, site, proposal) -> findings f-001 ... with
  |                rule_id, citation, measured / limit, fact_keys and sheet_refs (the sources of the
  |                facts the check read, ok and needs_info). A pass/fail finding with no sheet ref is
  |                flagged "decided from site data only".
  7. markups       build_markups: one bbox per source of each finding's primary fact (colour by status),
  |                the property-line polyline, and a bbox per remaining fact source (m-001 ...).
  8. commonly      lapc_corrections.commonly_cited(TriggerFlags from site flags + project type +
  |  cited         findings) -> "Commonly cited for projects like this" (context, never findings).
  9. summary       PlanCheckSummaryWriter (Claude Agent SDK when ANTHROPIC_API_KEY is set, template
  |                otherwise); cites a section per number; ends with the disclaimer.
 10. PDF           render_plancheck_pdf -> jobs/{id}/report.pdf, "Pre-check, not approval" on every page;
                   report.json to storage and the app database.
```

## 2. Facts: methods and thresholds

The fact vocabulary (`FACT_KEYS`, labels and units in `FACT_SPECS`) lives in
`lapc_rules.findings` and is shared by extraction, the checks, the API, the PDFs and the web app.
Site facts (`lot_width_ft`, `lot_depth_ft`, `average_slope_pct`, `height_district`,
`near_major_transit`, `buildable_area_sqft`) are filled by the API from the GIS lookup and never
extracted; `lot_area_sqft` is both (the Assessor value wins). Proposal facts are extracted or
hand-entered:

| fact key | primary method | fallbacks | default threshold |
|---|---|---|---|
| `lot_area_sqft` | `text_table`: title/area-table labels `LOT AREA`, `SITE AREA`, `PARCEL AREA` + area string | `vision` | 0.70 |
| `building_footprint_sqft` | `text_table`: `FOOTPRINT`, `BUILDING AREA`, `LOT COVERAGE AREA` | `computed` from `lot_coverage_pct` x lot area; `vision` | 0.65 |
| `lot_coverage_pct` | `text_table` `LOT COVERAGE ... %` | `computed` footprint / lot | 0.65 |
| `proposed_rfa_sqft` | `text_table`: `TOTAL RFA`, `RESIDENTIAL FLOOR AREA`, `TOTAL FLOOR AREA`, `TOTAL LIVING AREA` | `computed`: sum of `floor_area_by_level` | 0.70 |
| `floor_area_by_level` | `text_table`: rows `FIRST FLOOR / 1ST FLOOR / LEVEL 1 / SECOND FLOOR ...` with areas | `vision` | 0.65 |
| `proposed_height_ft` | `dimension_string` on elevation/section sheets near `T.O. ROOF`, `TOP OF ROOF`, `RIDGE`, `MAX HEIGHT`, `BUILDING HEIGHT`; else `text_table` `HEIGHT:` in project data | `vision` | 0.60 |
| `height_datum` | `text_table`: `MEASURED FROM (EXISTING\|NATURAL\|FINISHED) GRADE` -> `grade`; `DATUM` -> `datum`; else `unknown` (status ok, value `unknown`) | `vision` | 0.50 |
| `roof_slope_pct` | `text_table`: `ROOF SLOPE: 33 %`, `ROOF PITCH 4:12` | `vision` | 0.60 |
| `stories` | `text_table`: `STORIES:`, `N-STORY`, `TWO STORY` | `computed`: number of levels in `floor_area_by_level` | 0.60 |
| `front_setback_ft` / `side_setback_ft` / `rear_setback_ft` | `dimension_string` on the site plan near `F.Y.`, `FRONT YARD`, `FRONT SETBACK`, `S.Y.`, `SIDE YARD`, `R.Y.`, `REAR YARD` (side: the minimum of all side values) | `text_table` setback table; `vision` | 0.60 |
| `parking_spaces`, `parking_covered`, `parking_uncovered` | `text_table`: `PARKING: N COVERED, M UNCOVERED`, `GARAGE (2 CARS)`, `N SPACES` | `vision` | 0.60 |
| `open_space_sqft` | `text_table`: `USABLE OPEN SPACE`, `OPEN SPACE PROVIDED` | `vision` | 0.60 |
| `proposed_units` | `text_table`: `UNITS:`, `DWELLING UNITS`, `(N) UNITS`, `DUPLEX` -> 2, `SINGLE-FAMILY` -> 1 | `vision` | 0.65 |
| `units_by_habitable_rooms` | `text_table`: unit-mix rows (fewer than 3 / 3 / more than 3 habitable rooms) | `vision` | 0.60 |
| `adu_present`, `adu_type`, `adu_floor_area_sqft`, `adu_height_ft`, `adu_side_setback_ft`, `adu_rear_setback_ft` | `text_table`: `ADU`, `ACCESSORY DWELLING UNIT`, `JADU` and their areas/heights | `dimension_string` on ADU sheets; `vision` | 0.60 |

`DEFAULT_THRESHOLDS` in `lapc_extract.facts` carries `"default": 0.60` plus the per-fact values
above; `resolve_thresholds()` merges the optional `LAPC_EXTRACT_THRESHOLDS` JSON object (for
example `{"default":0.6,"lot_area_sqft":0.7}`; invalid JSON raises). The thresholds in force are
written into every report (`extraction.confidence_thresholds`).

`roof_slope_pct` and `units_by_habitable_rooms` are extracted beyond the contract's table because
`max_height` and `min_open_space` / `min_parking` read them; both are `FACT_KEYS` entries, so
`run_checks` consumes them directly.

### Always-emitted facts and the property-line second source

* `adu_present` is emitted for **every** set: `True` when an ADU/JADU label is found, else `False`
  with method `computed`, confidence 0.85, note "No sheet, schedule or note mentions an ADU/JADU."
  and the units line as its source when present. This is what lets `adu_allowance` come out as
  `not_applicable` ("No ADU proposed on the drawings.") instead of `needs_info`.
* `height_datum` is emitted whenever a height is found (`unknown` when no datum note exists, at
  the height's confidence minus 0.05). `check_max_height` then asks for the datum rather than
  deciding.
* `lot_area_sqft` carries a **second source** when the site plan has a closed rect/polyline
  covering more than 50 % of the page (a page border above 90 % is excluded):
  `SheetRef(page_index=<site plan>, bbox=<its bounding box>, raw_text="property line")`. The API
  draws it as the property-line polyline markup and never reads a value from it.

## 3. Confidence formula and the needs_info policy

Copied from `docs/dev/PHASE2_CONTRACTS.md` section 4 and the `lapc_extract/facts.py` module
docstring (the code is the reference when they differ):

* `text_table` = **0.90** when label and value sit in the same span or adjacent spans on a
  `title` / `area_table` sheet, **0.75** on any other sheet; keyword inferences with no explicit
  number (`DUPLEX` -> 2 units, `SINGLE-FAMILY` -> 1) count as 0.75; **minus 0.20** when two
  candidates for the same key disagree by more than 5 %.
* `dimension_string` = **0.85** when the label is within 40 pt of the number on a `site_plan` /
  `elevation` / `section` sheet (same span counts as 0 pt), **0.60** when further away (up to
  200 pt). For DXF sheets, whose `raster_px` space is 1600 px wide, the distances scale by
  `1600 / 792` (a letter-landscape page). A label whose dimension is partly illegible (`1?'-0"`)
  yields a candidate with `value=None` at **0.40**, so the fact becomes `needs_info` with its
  source kept rather than being guessed.
* `computed` = **min(confidence of inputs) minus 0.05** (footprint from coverage x lot area,
  coverage from footprint / lot area, total RFA from the per-level table, stories from the number
  of levels, `adu_present=False` at 0.85, `height_datum=unknown` at height confidence minus 0.05).
* `vision` = the model's own confidence capped at **0.90**.

**Policy.** A candidate below its threshold is emitted with `status="needs_info"`, `value=None`,
its sources kept and a `note` naming the threshold. A fact with no candidate at all is emitted as
`needs_info` with empty sources when it is relevant to the project type (ADU facts only when an ADU
is present or the type is `adu`; `open_space_sqft` / `units_by_habitable_rooms` only for
`small_multifamily`). **Below the threshold a fact is `needs_info`, never guessed**, and the checks
then report `needs_info`, never a value. The web app marks such rows "needs info - not guessed".

## 4. Backends and the vision failure policy

`SheetUnderstanding` is a protocol with `classify(sheet, png)`, `read_facts(sheet, png, wanted)`
and `usage()`. Two implementations:

* `DeterministicBackend` (name `deterministic`, model `None`): the text heuristics above; returns
  no candidates for facts it cannot read. **Default** whenever `ANTHROPIC_API_KEY` is unset
  (`LAPC_VISION_BACKEND=auto`) or `LAPC_VISION_BACKEND=deterministic`. No network.
* `ClaudeVisionBackend` (name `claude`, model `LAPC_VISION_MODEL`, default `claude-sonnet-5-5`):
  Anthropic Messages API with a base64 `image/png` block, the sheet text and the wanted fact keys,
  structured JSON output (`output_config` with a JSON schema for `{"sheet": ..., "facts": [...]}`).
  It is never asked whether anything complies. Confidences are clamped to 0.9. Used when
  `LAPC_VISION_BACKEND=claude`, or `auto` with a key.

**Failure policy (per sheet).** Any `anthropic.APIError` / `APIConnectionError`, timeout, JSON
parse failure or a response with `stop_reason == "refusal"` is caught for that sheet only: the
backend returns the deterministic result for the sheet and appends
`"vision backend unavailable for page N (<ExceptionName>); deterministic heuristics used"` to
`ExtractionResult.warnings`. A job never fails because the vision service is unreachable, **no
usage is recorded for failed calls** (`usage()` counts successful calls only), and
`ExtractionResult.backend` stays `"claude"` with the warnings telling the truth.

**Not verified here.** The Anthropic API is blocked in the build environment and no key was set,
so the Claude path is covered by a fake client (request shape, schema, parsing, clamping, per-sheet
fallback) and one `@pytest.mark.live` test. Developer command:
`LAPC_LIVE=1 ANTHROPIC_API_KEY=... .venv/bin/pytest -q packages/extract -m live`, then
`python -m lapc_extract.benchmark --sets benchmarks/synthetic --backend claude`. What reaches
Anthropic in vision mode: the page raster (PNG) and the sheet's text layer; nothing else from the
job (no address, no account data). The `cost_usd` in `usage()` is a list-price snapshot in
`backends/claude.py`, not a billing source of truth.

## 5. Adding a fact type

Every step is needed; the test suites pin most of them.

1. **Vocabulary.** Add a `FactSpec(label, unit, kind)` entry to `FACT_SPECS` in
   `packages/rules/lapc_rules/findings.py`. `FACT_KEYS = tuple(FACT_SPECS)` follows. The label and
   unit are what the API, the PDFs and the web app display.
2. **Checks.** If a check reads the fact, add the key to its `CHECK_FACT_KEYS` entry in the same
   module (primary / measured key first; `{yard}` is resolved from `rule.params["yard"]`). This is
   how `sheet_refs`, `fact_keys` and the markups are filled, so a fact missing here never produces
   a sheet reference. Extend the check in `checks.py` with pass / fail / needs_info /
   not_applicable tests.
3. **Extractor.** Add an extractor function in `packages/extract/lapc_extract/facts.py` following
   the existing ones (labels, method, the confidence formula of section 3), and register it where
   the per-key extractors are dispatched. Relevance to project types goes in the same place.
4. **Threshold.** Add the key to `DEFAULT_THRESHOLDS` (or rely on `default`), and document it in
   the table of section 2.
5. **Synthetic ground truth.** Teach `lapc_extract/synth.py` to print the fact on the right sheet
   and to write it into the `.truth.json` sidecar (`facts`), so the benchmark can score it.
6. **Benchmark column.** The harness scores every key present in the sidecars; check that the
   comparison tolerance in `benchmark.py` is right for the new kind of value (0.5 ft for lengths,
   1 % for areas and percentages, exact for counts / booleans / strings / dicts).
7. **Web label.** `apps/web/lib/plancheck.ts` carries the pinned `FACT_SPECS` label table for
   the facts panel; add the key there (the web builder owns `apps/web`; file an issue or hand it
   over rather than running `pnpm` from another package).
8. Run `LAPC_DATA_MODE=fixtures .venv/bin/pytest -q packages/rules packages/extract`, then
   `make synth && make benchmark` and check the new row in the report.

## 6. Benchmark procedure

```bash
make synth        # python -m lapc_extract.synth --out benchmarks/synthetic --seed 7 --count-per-type 3 --dxf
make benchmark    # python -m lapc_extract.benchmark --sets benchmarks/synthetic --backend ${LAPC_VISION_BACKEND:-deterministic} --out benchmarks/reports/<date>.md
```

`benchmarks/synthetic/`, `benchmarks/real/` and `benchmarks/reports/` are gitignored;
`benchmarks/README.md` describes the layout and the sidecar schema. The generator writes, per
project type (`single_family`, `duplex`, `small_multifamily`, `adu`), sets of 4-6 landscape
sheets with a title block, a cover sheet with the project-data table, a site plan with the
property line and yard dimension strings, floor plans with an area table, an elevation with the
height dimension and the datum note, and for `adu` an ADU sheet. Set `01` of each type is clean;
later sets carry seeded perturbations (`illegible_rear_setback` `1?'-0"`, `missing_table_row`,
`conflicting_duplicate`, `mixed_units_mm`, `rotated_text`, `no_text_layer`). Addresses and zone
strings are the three fixture sites; lot dimensions are synthetic stand-ins (flagged
`"synthetic": true`), no Assessor data was used.

Metric definitions (from `benchmarks/README.md`):

* **Fact precision / recall / F1** per key and overall. A truth fact is a true positive when the
  extracted fact is `ok` and within tolerance; a false positive when it is `ok` but wrong; a false
  negative when the truth exists and the fact is `needs_info` or absent. Precision measures "never
  guess wrong", recall "read what is there".
* **needs_info rate**: `needs_info` facts / emitted facts.
* **Calibration**: mean confidence of true positives vs false positives.
* **Illegible facts reported as needs_info**: on perturbed sets, the fraction of facts the sidecar
  marks illegible that came out `needs_info` or absent. Anything below 1.0 means a value was
  invented.
* **Finding status precision / recall** and **status accuracy**: Phase 1 `applicable_rules` +
  `run_check` on site facts + extracted `ok` facts, compared per `rule_id` with the sidecar's
  `expected_findings`.
* **Sheet-kind accuracy**: share of pages whose classified kind matches the sidecar.

Contract targets for the deterministic backend: unperturbed fact recall >= 0.9 and findings status
accuracy >= 0.9; on perturbed sets precision >= 0.95 and every illegible fact `needs_info`.

## 7. Recorded numbers (build environment, deterministic backend)

Recorded on **2026-11-04** in the build environment (no Anthropic access, deterministic backend),
seed 7, 2 sets per type with DXF twins (8 sets, 16 files), by:

```
.venv/bin/python -m lapc_extract.synth --out /tmp/lapc-synth --seed 7 --count-per-type 2 --dxf
.venv/bin/python -m lapc_extract.benchmark --sets /tmp/lapc-synth --backend deterministic --out /tmp/lapc-synth/report.md
```

The tables below are pasted verbatim from the generated `report.md` (the `extract` builder's run
and the infra re-run produced identical numbers). They describe extraction quality on a
**synthetic** corpus; real-set performance is unknown until section 8 is done.

### Unperturbed synthetic sets (contract targets apply here) - Sets scored: 8

| fact key | TP | FP | FN | precision | recall | F1 |
|---|---|---|---|---|---|---|
| `adu_floor_area_sqft` | 2 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `adu_height_ft` | 2 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `adu_present` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `adu_rear_setback_ft` | 2 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `adu_side_setback_ft` | 2 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `adu_type` | 2 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `building_footprint_sqft` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `floor_area_by_level` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `front_setback_ft` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `height_datum` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `lot_area_sqft` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `lot_coverage_pct` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `open_space_sqft` | 2 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `parking_covered` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `parking_spaces` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `parking_uncovered` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `proposed_height_ft` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `proposed_rfa_sqft` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `proposed_units` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `rear_setback_ft` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `roof_slope_pct` | 4 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `side_setback_ft` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `stories` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `units_by_habitable_rooms` | 4 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| **overall** | 148 | 0 | 0 | **1.000** | **1.000** | **1.000** |

| metric | value |
|---|---|
| needs_info rate (needs_info facts / emitted facts) | 0.000 |
| mean confidence of true positives | 0.869 |
| mean confidence of false positives | n/a |
| illegible facts reported as needs_info (0 facts) | n/a |

| status | TP | FP | FN | precision | recall | F1 |
|---|---|---|---|---|---|---|
| `pass` | 50 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `fail` | 14 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `needs_info` | 4 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `not_applicable` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| **status accuracy** (76 findings) | | | | | **1.000** | |

| metric | value |
|---|---|
| sheet-kind accuracy (36 sheets) | 1.000 |

### All synthetic sets (including perturbed) - Sets scored: 16

| fact key | TP | FP | FN | precision | recall | F1 |
|---|---|---|---|---|---|---|
| `adu_floor_area_sqft` | 4 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `adu_height_ft` | 4 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `adu_present` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `adu_rear_setback_ft` | 4 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `adu_side_setback_ft` | 4 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `adu_type` | 4 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `building_footprint_sqft` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `floor_area_by_level` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `front_setback_ft` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `height_datum` | 14 | 0 | 2 | 1.000 | 0.875 | 0.933 |
| `lot_area_sqft` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `lot_coverage_pct` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `open_space_sqft` | 4 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `parking_covered` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `parking_spaces` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `parking_uncovered` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `proposed_height_ft` | 14 | 0 | 2 | 1.000 | 0.875 | 0.933 |
| `proposed_rfa_sqft` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `proposed_units` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `rear_setback_ft` | 14 | 0 | 2 | 1.000 | 0.875 | 0.933 |
| `roof_slope_pct` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `side_setback_ft` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `stories` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `units_by_habitable_rooms` | 8 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| **overall** | 290 | 0 | 6 | **1.000** | **0.980** | **0.990** |

| metric | value |
|---|---|
| needs_info rate (needs_info facts / emitted facts) | 0.014 |
| mean confidence of true positives | 0.868 |
| mean confidence of false positives | n/a |
| illegible facts reported as needs_info (6 facts) | 1.000 |

| status | TP | FP | FN | precision | recall | F1 |
|---|---|---|---|---|---|---|
| `pass` | 84 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `fail` | 38 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `needs_info` | 14 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `not_applicable` | 16 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| **status accuracy** (152 findings) | | | | | **1.000** | |

| metric | value |
|---|---|
| sheet-kind accuracy (74 sheets) | 0.946 |

### Per-set summary

| set | format | perturbations | fact TP/FP/FN | findings match | sheets match | seconds |
|---|---|---|---|---|---|---|
| adu_01 | pdf | - | 21/0/0 | 9/9 | 6/6 | 0.02 |
| adu_01 | dxf | - | 21/0/0 | 9/9 | 6/6 | 0.02 |
| adu_02 | pdf | mixed_units_mm, no_text_layer | 21/0/0 | 9/9 | 5/6 | 0.04 |
| adu_02 | dxf | mixed_units_mm, no_text_layer | 21/0/0 | 9/9 | 5/6 | 0.01 |
| duplex_01 | pdf | - | 18/0/0 | 10/10 | 4/4 | 0.01 |
| duplex_01 | dxf | - | 18/0/0 | 10/10 | 4/4 | 0.01 |
| duplex_02 | pdf | conflicting_duplicate, rotated_text | 18/0/0 | 10/10 | 5/5 | 0.01 |
| duplex_02 | dxf | conflicting_duplicate, rotated_text | 18/0/0 | 10/10 | 5/5 | 0.01 |
| single_family_01 | pdf | - | 17/0/0 | 9/9 | 4/4 | 0.01 |
| single_family_01 | dxf | - | 17/0/0 | 9/9 | 4/4 | 0.01 |
| single_family_02 | pdf | illegible_rear_setback, rotated_text | 15/0/1 | 9/9 | 4/4 | 0.01 |
| single_family_02 | dxf | illegible_rear_setback, rotated_text | 15/0/1 | 9/9 | 4/4 | 0.01 |
| small_multifamily_01 | pdf | - | 18/0/0 | 10/10 | 4/4 | 0.01 |
| small_multifamily_01 | dxf | - | 18/0/0 | 10/10 | 4/4 | 0.01 |
| small_multifamily_02 | pdf | missing_table_row, no_text_layer | 17/0/2 | 10/10 | 3/4 | 0.04 |
| small_multifamily_02 | dxf | missing_table_row, no_text_layer | 17/0/2 | 10/10 | 3/4 | 0.01 |

Reading the numbers: the six false negatives on the full corpus are exactly the perturbed illegible
facts (the `1?'-0"` rear setback and the rasterised elevation's height + datum), all reported as
`needs_info` (illegible -> needs_info = 1.000), which is the behaviour the policy demands. The four
sheet misclassifications are the rasterised no-text-layer pages, which carry no readable title
block for the deterministic backend. The `extract` builder also checked seeds 1-3 with 4 sets per
type: unperturbed recall / precision / findings / sheets all 1.000; all-set recall 0.977-0.983,
precision 1.000, illegible -> needs_info 1.000.

A perfect score on a synthetic corpus produced by the same team says the pipeline does what its
generator expects, not that it reads real LADBS submittals; treat the real-set benchmark (section
8) as the number that matters.

## 8. Adding real anonymised LADBS sets and correction letters

Real sets and letters are private and **never committed** (`benchmarks/real/` and
`packages/corrections/lapc_corrections/data/work/` are gitignored). Sources: public LADBS
correction sheets and Information Bulletins (generic wording), ePlanLA case records obtained
**only with the applicant's written consent and downloaded by hand** (ePlanLA is never automated),
and design partners under a data-use agreement. ZIMAS is never scraped.

1. Create `benchmarks/real/<set-id>/` with the plan set as `set.pdf` (or `set.dxf`; DWG must be
   converted to DXF first).
2. Anonymise: strip owner / applicant / architect names and signatures, replace the APN with one of
   the fixture APNs (`5503-016-001`, `5589-009-001`, `4226-013-012`) and the address with the
   matching fixture address from `packages/geo/fixtures/sites.json`, remove permit and case
   numbers.
3. Write `truth.json` in the sidecar schema (`facts` by hand from the sheets; `site` from the
   recorded feasibility lookup). Build `expected_findings` from the **actual LADBS correction
   letter**: each item maps to a `rule_id` with status `fail`; rules the letter does not mention
   and the drawings satisfy are `pass`. Put the letter, item by item and anonymised the same way,
   in `corrections.txt` so the mapping can be audited. Numbers written from memory are
   `needs_verification`, never `verified`.
4. Run `python -m lapc_extract.benchmark --sets benchmarks/synthetic --real benchmarks/real
   --backend deterministic --out benchmarks/reports/$(date +%F).md`; real sets get their own
   section in the report.
5. For the corrections model, feed the anonymised letters to
   `python -m lapc_corrections.training ingest --in <letters>/`, then `normalise`, `label`
   (review the `needs_review` items by hand), `fit` and `evaluate`; point `LAPC_CORRECTIONS_MODEL`
   at the saved `model.json`. Regex redaction is a second pass, not a substitute for reading the
   letter before it leaves your machine (`packages/corrections/lapc_corrections/data/README.md`).

## 9. Limits (by design, this phase)

* **No OCR.** Scanned, raster-only PDFs have no text layer; the deterministic backend reports
  their facts as `needs_info` and the set carries the warning
  `page N has no text layer; scanned sets need the vision backend`.
* **No north arrow or scale bar detection**, and **no scale inference** from vector geometry: no
  length is measured off line work; only dimension strings and tables are read.
* **DXF only, not DWG.** Convert DWG to DXF first; `.dwg` raises `UnsupportedFormat` and the API
  answers `400 unsupported_file_type`.
* **Vision unverified.** The Claude vision backend is tested with a fake client only (section 4).
* **Synthetic numbers only.** Section 7 is the deterministic backend on a synthetic corpus; real
  LADBS sets are pending (section 8), as are threshold tuning on real data and the Clerk / Stripe
  live checks listed in `docs/VERIFICATION.md`.
* Extraction reads the drawings; it never looks up ZIMAS, never submits to ePlanLA, and never
  decides. Findings are decided by `lapc_rules` and are a pre-check, not approval.
