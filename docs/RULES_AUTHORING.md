# Authoring rule packs (`packages/rules`)

`lapc_rules` is the deterministic half of la-plancheck. Claude extracts facts and explains results;
this package decides. Every number a report shows comes from a YAML rule that carries an LAMC (or
California Government Code) citation, a plain-English explanation and a `review_status`. Reports built
on it are a **pre-check, not approval**.

This document covers the pack layout, the YAML schema field by field, how to add zones, rules and
check functions, the versioning and review workflow, how the tests are organised, and how Phase 2
drawing extraction will feed the check functions.

## 1. Layout

```
packages/rules/
  la_city/residential_zoning.yaml   the City of LA residential pack (one file = one pack)
  la_city/archive/                  frozen copies of published versions (create on first bump)
  lapc_rules/
    models.py     pydantic models: RulePack, ZoneDef, Rule, Citation, AppliesTo, ParsedZone,
                  SiteFacts, Envelope, EnvelopeItem, CheckResult
    loader.py     load_pack(path), load_packs(dir), default_pack(), validate_pack()
    zones.py      parse_zone_string("[Q]R1-1-HCR"), zone_family(), SUPPORTED_ZONE_CODES
    registry.py   @register_check(name), get_check(name), known_checks()
    checks.py     the check functions (pure: params + facts -> CheckResult)
    envelope.py   applicable_rules(), build_envelope(), run_check(), sb9_eligibility(), adu_allowances()
    __main__.py   python -m lapc_rules envelope|zone|validate
  tests/
```

`default_pack()` reads `$LAPC_RULES_DIR` (default `packages/rules/la_city`) and returns the pack with
`pack_id: la_city_residential_zoning`. Packs are cached per directory; call
`lapc_rules.loader.clear_cache()` after changing the directory in a test.

Quick checks while authoring:

```bash
cd la-plancheck
.venv/bin/python -m lapc_rules validate                       # schema + cross-reference validation
.venv/bin/python -m lapc_rules envelope "R1-1" --lot-area 6000
.venv/bin/python -m lapc_rules envelope "R1-1" --lot-area 6000 --hillside --slope 20 --json
.venv/bin/python -m lapc_rules zone "(T)(Q)R4-2"
.venv/bin/pytest packages/rules -q
```

## 2. YAML schema

The pack models use `extra="forbid"`: an unknown or misspelled key fails validation. Dates are ISO
(`2025-01-01`, unquoted is fine); `version` must be quoted so YAML keeps it a string.

### Pack header

| field | type | meaning |
|---|---|---|
| `pack_id` | str | Stable id, e.g. `la_city_residential_zoning`. Reported as `envelope.rules_pack`. |
| `jurisdiction` | str | `City of Los Angeles, California`. |
| `code` | str | Code family the pack is built on (`LAMC`). |
| `code_edition` | str | Which edition / amendments the numbers reflect (Chapter 1 zoning, BMO/BHO 2017, state law as of ...). |
| `effective_date` | date | Earliest date the whole pack is valid for. No rule may be dated earlier. |
| `version` | str | `"2025.1"`: year of the code edition, then a sequence number. Reported as `envelope.rules_version`. |
| `source_urls` | map str -> str | Where the text was read. The first LAMC entry carries the YAML anchor `&lamc_url` reused by rule citations. |
| `zone_groups` | map str -> list[str] | Named lists of zone codes. They exist so YAML anchors (`&r1_family`) can be defined once and referenced from rules (`zones: *r1_family`). Every member must be in `zones`. |
| `zones` | list[ZoneDef] | The zone table. |
| `rules` | list[Rule] | The rules. |

### ZoneDef

| field | meaning |
|---|---|
| `code` | Zone class exactly as ZIMAS writes it before the first dash: `R1`, `R1V2`, `RE15`, `RD1.5`. |
| `display_name` | `R1 One-Family Zone` (the API's `zone_description` is `display_name (LAMC lamc_section)`). |
| `family` | `R1`, `RS`, `RE`, `RA`, `RD`, `R2`, `R3` - must agree with `zone_family(code)`. |
| `lamc_section` | Section that defines the zone: RA 12.07, RE 12.07.01, RS 12.07.1, R1 12.08, R2 12.09, RD 12.09.1, R3 12.10. |
| `purpose` | One or two sentences for a homeowner. |
| `notes` | Optional. |

### Rule

| field | type | meaning |
|---|---|---|
| `id` | str `^[a-z0-9_.-]+$` | Unique, stable, never reused: `<zone or ordinance>.<topic>`, e.g. `r1.front_yard`, `bho.rfa.r1`. The API and web link to it. |
| `title` | str | Short label shown in the envelope for informational rows. |
| `applies_to.zones` | list[str] | Zone codes (or a `*group` alias). Every code must exist in `zones`. |
| `applies_to.hillside_area` | bool, optional | Rule applies only when the site is / is not in an LAMC 12.03 Hillside Area. |
| `applies_to.hcr` | bool, optional | Hillside Construction Regulation district. |
| `applies_to.height_district` | list[str], optional | Only these height districts (`1`, `1L`, `1VL`, `1XL`, `1SS`, `2`, `3`, `4`). Usually not needed: use a `by_height_district` table in `params` instead. |
| `applies_to.near_major_transit` | bool, optional | Within 1/2 mile of a major transit stop. Unknown (`None`) never matches a conditioned rule. |
| `category` | enum | `lot`, `density`, `height`, `setback`, `floor_area`, `lot_coverage`, `open_space`, `parking`, `adu`, `sb9`, `informational`. Drives the SB 9 / ADU helpers. |
| `check` | str | Registered check function name (section 4). |
| `params` | map | Inputs to the check (section 4 lists each check's keys). |
| `citation.code` | str | `LAMC` or `Gov. Code`. |
| `citation.section` | str | `12.08 C.1`, `12.21 C.10(b)`, `65852.21 / 66411.7`. |
| `citation.title` | str | The section heading. |
| `citation.url` | str | American Legal URL. The Chapter 1 Article 2 root is acceptable when the deep anchor is unknown. |
| `explanation` | str | Plain English for a homeowner: what the rule means for their project, no jargon, no "approved". |
| `effective_date` | date | When this rule text took effect; not earlier than the pack's date. |
| `review_status` | enum | `verified` or `needs_verification` (section 6). |
| `notes` | str, optional | Caveats, ordinance numbers, what is not modelled. Shown in the envelope row's `notes`. |

Conditions are AND-ed. When two applicable rules emit the same envelope key, `build_envelope` keeps
the rule with more active conditions and writes `Supersedes <other id>` into the row's notes. This is
how the Baseline Hillside rules (`hillside_area: true`) replace the Baseline Mansionization rules
(`hillside_area: false`) without any special casing in code.

## 3. Adding a zone

1. Add a `ZoneDef` to `zones` with the correct `family` and `lamc_section`.
2. Add the code to the relevant `zone_groups` lists (`all_residential` must stay equal to the full
   zone table; `single_family | multi_family` must cover it - tests enforce both).
3. Add the code to `SUPPORTED_ZONE_CODES` in `lapc_rules/zones.py` (a test asserts it matches the
   YAML) and, if it is a new family, a pattern in `_FAMILY_PATTERNS`.
4. Give it at least lot, density, height, setback, parking and ADU rules
   (`tests/test_pack_content.py::test_every_zone_has_core_rules`).

## 4. Adding a rule: check functions and their params

Each check is a pure function `check(params: dict, facts: dict) -> CheckResult` registered with
`@register_check("name")` in `checks.py`. `envelope.py` has a matching *producer* that turns the same
`params` into `EnvelopeItem` rows. Add both when you add a check name, and add it to
`tests/test_checks.py::CONTRACT_CHECKS`.

| check | params | envelope keys | facts used by the check |
|---|---|---|---|
| `min_lot_area` | `min_lot_area_sqft`, `min_lot_width_ft` | `min_lot_area_sqft`, `min_lot_width_ft` | `lot_area_sqft`, `lot_width_ft` |
| `max_density` | `lot_area_per_unit_sqft`, `max_units`, `dwelling_type` | `lot_area_per_unit_sqft`, `max_density_units` | `lot_area_sqft`, `proposed_units` |
| `max_height` | `height_ft`, `flat_roof_height_ft`, `flat_roof_slope_threshold_pct`, `max_stories`, or `by_height_district: {"1": {...}, default: {...}}` (`height_ft: null` + `note` = no numeric limit) | `max_height_ft`, `max_stories` | `height_district`, `proposed_height_ft`, `roof_slope_pct`, `stories` |
| `min_setback` | `yard` (front/side/rear), `min_ft`, `pct_of_lot_depth`, `pct_of_lot_width`, `max_required_ft`, `per_story_above_2nd_ft`, `per_story_cap_ft`, `prevailing_setback`; narrow-lot clause `narrow_lot_below_width_ft` / `narrow_lot_pct_of_width` / `narrow_lot_min_ft` (replaces `min_ft` when the lot is narrower; `needs_info` on the width when it would decide) | `<yard>_setback_ft` | `<yard>_setback_ft`, `lot_depth_ft`, `lot_width_ft`, `stories` |
| `max_rfa_ratio` | `ratio` (x lot area) or `far` + `basis: buildable_area`; either flat or a `by_height_district: {"1": {far: 3.0}, ..., default: {...}}` table resolved like `max_height` | `max_far`, `max_rfa_sqft` | `proposed_rfa_sqft`, `lot_area_sqft` / `buildable_area_sqft`, `height_district` (with a table) |
| `max_rfa_hillside_slope_band` | `bands: [{min_slope_pct, max_slope_pct (null = open), ratio}]` | `max_far`, `max_rfa_sqft` | `average_slope_pct`, `lot_area_sqft`, `proposed_rfa_sqft` |
| `max_lot_coverage` | `max_pct` | `max_lot_coverage_pct` | `lot_coverage_pct` or `building_footprint_sqft` + `lot_area_sqft` |
| `min_open_space` | `min_units`, `per_unit_sqft: {lt3, eq3, gt3}` | `open_space_sqft` | `proposed_units`, `units_by_habitable_rooms: {lt3, eq3, gt3}`, `open_space_sqft` |
| `min_parking` | `spaces_per_dwelling`, `covered` or `per_unit_by_habitable_rooms: {lt3, eq3, gt3}`; `ab2097_transit_exemption` | `parking_spaces` | `parking_spaces`, `near_major_transit`, `proposed_units`, `units_by_habitable_rooms` |
| `adu_allowance` | `max_detached_sqft`, `by_right_sqft`, `max_height_ft`, `max_height_near_transit_ft`, `max_height_attached_ft`, `side_rear_setback_ft`, `jadu_max_sqft`, `no_parking_near_transit` | `adu_max_sqft`, `adu_height_ft`, `adu_setback_ft`, `jadu_max_sqft` | `adu_type`, `adu_floor_area_sqft`, `adu_height_ft`, `adu_side_setback_ft`, `adu_rear_setback_ft`, `near_major_transit` |
| `informational` | `key` (envelope key), `summary`, anything else the helpers read | `key` (`value` null; `hcr_regulations` and `ab2097_parking` are the known keys - add new ones to `KEY_ORDER` and the web category map). Rules of category `sb9` are kept out of the envelope and surfaced through `sb9_eligibility()` / `sb9_summary()` | none; always `not_applicable` |

Rules of thumb:

* A check returns `needs_info` whenever a fact it needs is missing. It never assumes.
* A check returns `not_applicable` when the rule does not bite (fewer than 6 units for open space,
  AB 2097 near transit, informational rules).
* Boundary values pass (`<=` limit, `>=` minimum). Density rounds down; lot area and slope use
  `[min, max)` bands.
* `review_status` of the envelope row is the rule's, unchanged.

### Worked example: adding an RS lot-coverage rule

Suppose the next edition adds a 50% lot-coverage cap to RS. The LAMC text is in 12.07.1 C.

1. Read the text on American Legal and note the ordinance that added it (say Ord. No. 190,000).
2. Append to `rules` in `la_city/residential_zoning.yaml`:

   ```yaml
   - id: rs.lot_coverage
     title: RS maximum lot coverage
     applies_to: {zones: [RS]}
     category: lot_coverage
     check: max_lot_coverage
     params: {max_pct: 50}
     citation: {code: LAMC, section: "12.07.1 C.6", title: "RS Suburban Zone - Lot Coverage", url: *lamc_url}
     explanation: Buildings on an RS lot may cover no more than half of the lot area.
     effective_date: 2026-01-01
     review_status: verified
     notes: Verified against American Legal 2026-02-01; added by Ord. No. 190,000.
   ```

3. Because the pack is published, bump the header (`version: "2026.1"`, `effective_date: 2026-01-01`)
   after copying the current file to `la_city/archive/residential_zoning-2025.1.yaml` (section 5).
4. Run `python -m lapc_rules validate` - it rejects an unknown check, a zone not in the table, a
   missing citation, a duplicate id, or a rule dated before the pack.
5. Add a test in `tests/test_envelope.py`:

   ```python
   def test_rs_lot_coverage(pack):
       env = build_envelope(pack, parse_zone_string("RS-1"), SiteFacts(lot_area_sqft=8000))
       item = env.get("max_lot_coverage_pct")
       assert item.value == 50 and item.rule_id == "rs.lot_coverage"
   ```

6. `pytest packages/rules -q && ruff check packages/rules && ruff format packages/rules`.

If the rule needs a *new* check function, add it to `checks.py` with `@register_check`, add a producer
to `_PRODUCERS` in `envelope.py`, document its params/facts in the table above, and add pass / fail /
boundary / needs_info cases to `tests/test_checks.py`.

## 5. Versioning policy

* A pack version is immutable once a report has been generated from it: reports record
  `rules_pack` + `rules_version` + `effective_date`, and a reader must be able to reproduce them.
* **Never edit a published version in place.** To change a number, add a rule, or fix a citation:
  1. copy the current file to `la_city/archive/residential_zoning-<version>.yaml`
     (the loader only reads the top-level directory, so archived packs are inert),
  2. bump `version` (`2025.1` -> `2025.2` for corrections within the same code edition;
     `2026.1` for a new edition or new ordinance), set `effective_date` to the date the change in
     law took effect (or today for corrections), and set each changed rule's `effective_date`,
  3. describe the change in the file's header comment.
* Typo fixes in `explanation` / `notes` that change no number and no citation may be made in place
  **before** the version ships; after that they follow the same bump.
* Rule ids are never reused for a different meaning. Retire a rule by deleting it in the new version.

## 6. `review_status` workflow

`needs_verification` is the honest default: it means the number was entered from memory, a summary
sheet, or a secondary source. **As of 2025.1 every rule in the pack is `needs_verification`**:
nothing has been compared against the live code text yet. The CLI `validate` command prints the
count of each status so the backlog is visible.

To move a rule to `verified`:

1. Open the section on American Legal (`source_urls.lamc_chapter_1_article_2`, then navigate to the
   section; for state law use leginfo.legislature.ca.gov).
2. Confirm the number, the formula (percentage / cap / per-story increase) and the subsection letter
   and paragraph in `citation.section`. Fix them if they differ.
3. Record in `notes`: the date checked and the ordinance number that enacted the current text
   (American Legal prints the ordinance history under each section, e.g. "Amended by Ord. No.
   184,802, Eff. 3/17/17"). A test fails if a rule is `verified` without an ordinance number in its
   notes.
4. Set `review_status: verified`.
5. Because this changes the pack, follow section 5 (new version).

A false `verified` is worse than `needs_verification`: the report tells the homeowner which rows a
human has confirmed.

## 7. Tests

```
tests/test_zones.py         parse_zone_string over every contract example, unknown strings, families
tests/test_checks.py        every check: pass / fail / boundary / needs_info / not_applicable
tests/test_loader.py        default pack, caching, LAPC_RULES_DIR, every validation error path
tests/test_pack_content.py  invariants of the YAML: citations, review_status, coverage per zone
tests/test_envelope.py      R1 flat vs hillside, RD1.5 density, R3 open space, parking, HD tables,
                            condition handling, specificity/supersede, run_check
tests/test_sb9_adu.py       SB 9 eligibility matrix, ADU allowances
tests/test_cli.py           python -m lapc_rules envelope / zone / validate
```

Tests never touch the network. `tests/test_loader.py` builds mutated copies of the shipped pack in
`tmp_path` to exercise each validation error. Run them with `.venv/bin/pytest packages/rules -q`;
the root `uv run pytest` includes them.

## 8. Phase 2: checks against extracted drawing facts

The envelope answers "what can I build here". Phase 2 asks "does this drawing set fit". The plan:

1. Claude (Agent SDK) reads the drawings and **extracts facts** into the flat dict vocabulary in
   section 4 - `proposed_height_ft`, `roof_slope_pct`, `stories`, `front_setback_ft`,
   `proposed_rfa_sqft`, `proposed_units`, `units_by_habitable_rooms`, `parking_spaces`,
   `adu_type` ... - each with a page reference and a confidence. Site facts (`lot_area_sqft`,
   `hillside_area`, `average_slope_pct`, `near_major_transit`, `height_district`) come from
   `lapc_geo` and the parsed zone string, not from the model.
2. Deterministic code runs every applicable rule:

   ```python
   pack = default_pack()
   zone = parse_zone_string(site_lookup.zoning[0].zone_string, pack.zone_codes())
   facts = {**site_facts_as_dict, **extracted_facts, "height_district": zone.height_district}
   results = [run_check(rule, facts) for rule in applicable_rules(pack, zone, site)]
   ```

   Each `CheckResult` carries `status`, `rule_id`, `measured`, `limit`, `message`. `needs_info`
   results become questions back to the extractor ("which sheet shows the roof slope?") rather than
   guesses.
3. Claude **explains** the results - one paragraph per failing or needs-info rule, quoting the rule's
   `explanation` and `citation` - and never changes a status. The report still says "pre-check, not
   approval".

Keep this split when adding checks: anything that decides belongs in `checks.py` with tests; anything
that reads a drawing or writes prose belongs to the agent.
