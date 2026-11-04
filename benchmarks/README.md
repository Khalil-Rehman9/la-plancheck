# Extraction benchmarks

Measures how well `lapc_extract` reads drawing sets, and how the deterministic checks fare on
what it reads. A benchmark score describes extraction quality for a **pre-check**; it says nothing
about whether any project is approvable.

Layout (everything but this README and `.gitkeep` is gitignored):

```
benchmarks/
  README.md, .gitkeep
  synthetic/      generated sets: <type>_<nn>.pdf [.dxf] + <type>_<nn>.truth.json
  real/           anonymised LADBS sets: <set-id>/{set.pdf | set.dxf, truth.json, corrections.txt}
  reports/        <date>.md + <date>.json written by the harness
```

## 1. Generate synthetic sets

```
.venv/bin/python -m lapc_extract.synth --out benchmarks/synthetic --seed 7 --count-per-type 3 --dxf
```

Per project type (`single_family`, `duplex`, `small_multifamily`, `adu`) this writes
`count-per-type` sets of 4-6 landscape sheets: cover sheet with the project-data table, site plan
with property line and yard dimension strings, floor plans with an area table, elevations with the
height dimension and the datum note `HEIGHTS MEASURED FROM EXISTING GRADE`, sometimes a section,
and an ADU sheet for `adu` sets. Addresses and zone strings are the three fixture sites in
`packages/geo/fixtures/sites.json`; lot dimensions are synthetic. Set `01` of each type is clean;
later sets carry seeded perturbations: `illegible_rear_setback` (`1?'-0"`), `missing_table_row`,
`conflicting_duplicate`, `mixed_units_mm`, `rotated_text`, `no_text_layer` (rasterised sheet).
`--dxf` writes a DXF twin with the same texts and lines. The generator is deterministic per seed
(the sidecars are byte-identical across runs).

The `.truth.json` sidecar holds `project_type`, `address`, `zone_string`, `site` (SiteFacts
fields), `sheets` (page index, number, kind), `facts` (the true values, `FACT_KEYS` vocabulary),
`expected_findings` (`rule_id` + `status`, computed with Phase 1 `applicable_rules` + `run_check`
from the facts that stay legible, excluding the `sb9` and `informational` categories),
`perturbations` and `illegible_facts`.

## 2. Run the benchmark

```
.venv/bin/python -m lapc_extract.benchmark --sets benchmarks/synthetic [--real benchmarks/real] \
    --backend deterministic --out benchmarks/reports/$(date +%F).md
```

`--backend claude` uses the Anthropic vision backend (`ANTHROPIC_API_KEY`, `LAPC_VISION_MODEL`);
`auto` picks `claude` when a key is set. The Markdown report carries the exact command line and one
table per section; a JSON twin (`BenchmarkResult`) is written next to it. `lapc_extract.benchmark.run()`
returns the same object for tests.

## 3. What the metrics mean

* **Fact precision / recall / F1** (per key and overall). A truth fact is a *true positive* when
  the extracted fact is `ok` and within tolerance (0.5 ft for lengths, 1 % for areas and
  percentages, exact for counts, booleans, strings and dicts); a *false positive* when it is `ok`
  but wrong; a *false negative* when the truth exists and the fact is `needs_info` or absent.
  `ok` facts for keys the sidecar does not list are *unscored*. Precision therefore measures
  "never guess wrong", recall "read what is there".
* **needs_info rate** - share of emitted facts that are `needs_info`. Low on clean sets; expected
  to rise on perturbed sets, because a fact that cannot be read must be `needs_info`, not a guess.
* **Calibration** - mean confidence of true positives vs false positives; the TP mean should be
  clearly higher.
* **Illegible facts reported as needs_info** - on perturbed sets, the fraction of facts the sidecar
  marks illegible that came out as `needs_info` or absent. Anything below 1.0 means a value was
  invented.
* **Finding status precision / recall** - Phase 1 checks on site facts + extracted `ok` facts,
  compared per `rule_id` with `expected_findings`; *status accuracy* is the share of findings with
  the expected status.
* **Sheet-kind accuracy** - share of pages whose classified kind matches the sidecar.

Metrics are reported for the **unperturbed** subset (the contract targets: fact recall >= 0.9,
findings status accuracy >= 0.9) and for **all** sets (precision must stay >= 0.95 and illegible
facts must be `needs_info`). Real sets are reported in their own section.

## 4. Adding real (anonymised) LADBS sets

Real sets are private: `benchmarks/real/` is gitignored and must never be committed.

1. Create `benchmarks/real/<set-id>/` and copy the plan set as `set.pdf` (or `set.dxf`).
2. Anonymise: strip owner / applicant / architect names and signatures, replace the APN with one of
   the fixture APNs (`5503-016-001`, `5589-009-001`, `4226-013-012`) and the address with the
   matching fixture address from `packages/geo/fixtures/sites.json`, remove permit and case numbers.
3. Write `truth.json` in the sidecar schema above (`facts` by hand from the sheets; `site` from the
   recorded feasibility lookup). Build `expected_findings` from the **actual LADBS correction
   letter**: each correction item maps to a `rule_id` of the pack with status `fail`; rules the
   letter does not mention and the drawings satisfy are `pass`; put the letter text, item by item,
   in `corrections.txt` (anonymised the same way) so the mapping can be audited. Numbers written
   from memory are `needs_verification`; do not label them verified.
4. Run the harness with `--real benchmarks/real`.
