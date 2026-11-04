# lapc-corrections

Python package `lapc_corrections`: the curated, cited table of corrections commonly issued by LADBS
and City Planning for **residential zoning** items in the City of Los Angeles, the deterministic
`commonly_cited` selector, optional model predictions from a saved training model, and the
training scaffold for public correction letters.

**Nothing in this package is a finding.** Findings come from `lapc_rules.run_checks` and the
versioned YAML rule pack. A correction is shown as context ("Commonly cited for projects like
this"), never as a pass/fail, and the API never maps one to a `Finding`. Every report that uses it
is a pre-check, not an approval.

## Public API (contract section 5)

```python
from lapc_corrections import (
    Correction, CorrectionTable, TriggerFlags, TRIGGER_NAMES,
    load_table, default_table, CorrectionTableError,
    commonly_cited, model_predictions, merge,
)

table = default_table()                       # lru_cache'd lapc_corrections/data/corrections.yaml
row = table.get("zon.height.datum")           # Correction | None
flags = TriggerFlags(
    project_type="single_family", hpoz=True,
    finding_categories_failed=["height", "setback"], finding_categories_needs_info=[],
)
rows = commonly_cited(flags, limit=12)        # deterministic, curated only
```

* `Correction` (YAML-authored, `extra="forbid"`): `correction_id`, `topic`, `text`, `citation`
  (`lapc_rules.Citation`, LAMC / Gov. Code only), `project_types`, `triggered_by`, `frequency`,
  `source`, `review_status`, `notes`.
* `TriggerFlags`: what the API passes in - project type, site overlays (hillside, HCR, HPOZ,
  historic resource, coastal, specific plan, VHFHSZ, transit), `adu_present`, `multi_family` and
  the finding categories that failed / need information.
* `commonly_cited(flags, table=None, *, limit=12)`: rows whose `project_types` exclude the project
  type are dropped; `always` rows are always eligible; a row with other triggers is eligible when
  any of its trigger flags is on. Ordering: frequency rank (`very_common` first), then rows whose
  topic matches a failed / needs_info finding category, then `correction_id`.
* `model_predictions(flags, model_path, table=None, *, limit=12)`: rows ranked by a saved
  `FrequencyModel` / `SklearnModel` with `source="model"`; only ids present in the curated table
  are returned (the model never invents a correction). The API uses it only when
  `LAPC_CORRECTIONS_MODEL` points at a saved model.
* `merge(curated, model, limit)`: de-duplicated by `correction_id`, curated rows first.

## How the API uses it

1. Build `TriggerFlags` from the site lookup (overlays), the proposal (project type, ADU) and the
   findings (`status in {fail, needs_info}` -> their `category`).
2. `commonly_cited(flags)`; when `LAPC_CORRECTIONS_MODEL` is set, `merge(curated,
   model_predictions(flags, path), limit)`.
3. Render the rows under **"Commonly cited for projects like this"** with their citation, never in
   the findings list.

## Status: unverified citations

Every row of `data/corrections.yaml` is `review_status: needs_verification`. The rows were written
from knowledge of LADBS correction sheets and the Zoning Code in an environment that cannot reach
American Legal Publishing or `ladbs.org`; the exact developer step to verify them is in
`lapc_corrections/data/README.md`. The loader enforces: LAMC / Gov. Code citations only, no
building-code tokens (building code text is copyrighted and out of scope), no
approved/approval/compliant/compliance in any correction text.

## Training scaffold

```sh
python -m lapc_corrections.training ingest --in <dir of .txt/.pdf letters> [--work DIR]
python -m lapc_corrections.training normalise
python -m lapc_corrections.training label
python -m lapc_corrections.training fit --model auto|frequency|sklearn
python -m lapc_corrections.training evaluate --k 5
```

Stages exchange JSONL under `--work` (default `lapc_corrections/data/work/`, gitignored). On the
three synthetic letters `evaluate` holds out one letter and reports precision@5 = 0.0: the two
training letters share no correction ids with the held-out one, so the number only proves the
pipeline runs. A meaningful figure needs real, anonymised letters (`data/README.md`).
`FrequencyModel` (Laplace-smoothed co-occurrence, pure python) is the default; `SklearnModel`
(one-vs-rest logistic regression) is used only when `import sklearn` succeeds - scikit-learn is
**not** installed in the workspace and stays optional. Three synthetic letters in
`lapc_corrections/data/sample_letters/` let the pipeline run in tests; real letters are sourced
and anonymised by the developer and never committed.

## Tests

```sh
cd /home/user/la-plancheck
LAPC_DATA_MODE=fixtures .venv/bin/pytest -q packages/corrections
.venv/bin/ruff check packages/corrections && .venv/bin/ruff format --check packages/corrections
```
