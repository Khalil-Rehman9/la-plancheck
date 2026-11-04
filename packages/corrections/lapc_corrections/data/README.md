# Corrections data

`corrections.yaml` is the curated table of corrections commonly issued by LADBS and City Planning
for **residential zoning** items in the City of Los Angeles. The API shows a selection of its rows
under "Commonly cited for projects like this". **No row is a finding**; the table never decides
pass/fail, and the API never maps a correction to a `Finding`.

## Status: every row is `review_status: needs_verification`

The rows were written from knowledge of the structure of LADBS zoning correction sheets, City
Planning clearance conditions and the LAMC Chapter 1 Article 2 zoning text. The build environment
in which they were written could not reach American Legal Publishing (`codelibrary.amlegal.com`),
`ladbs.org` or `planning.lacity.gov`, so **nothing in the table has been compared with the published
code text or a published LADBS correction sheet**. Per the product principles, a number or section
entered from memory is `needs_verification`, never `verified`.

### Verification step (developer machine)

For each row:

1. Open the cited section on American Legal Publishing (the `url` is the LAMC chapter root; use
   the table of contents to reach the section) or on `leginfo.legislature.ca.gov` for the
   Government Code.
2. Confirm the section number, the title and that the paraphrased correction describes what the
   section regulates. Compare with the matching item on the published LADBS zoning correction
   sheet or Information Bulletin where one exists (LADBS publishes correction sheets and
   Information Bulletins at `ladbs.org` under Forms & Publications).
3. Fix the row if needed, set `review_status: verified` and record the source in `notes` (e.g.
   `notes: "verified against LAMC 12.21 A.5 as amended by Ord. 18x,xxx; LADBS correction sheet
   ZC-xx (2024)"`). The loader refuses a `verified` row without `notes`.
4. Bump `version` / `effective_date` of the table (never edit a published version in place).

`.venv/bin/pytest -q packages/corrections` must stay green after the edit: the tests check the
schema, the citation code family, the forbidden words and the building-code token ban.

## Content rules enforced by the loader

* Citation `code` is `LAMC` or `Gov. Code`. **Building code text (CBC / CRC / IBC / IRC / ICC,
  Title 24) is copyrighted and must not appear anywhere in this package**; Phase 2 is zoning only.
* A correction `text` never says approved / approval / compliant / compliance. Corrections are
  phrased as "show", "dimension", "provide", "demonstrate", "obtain clearance".
* `triggered_by` names come from `lapc_corrections.TRIGGER_NAMES`; `always` means the row is
  eligible for every project of its `project_types`.
* Every topic has at least one row; `correction_id`s are unique.

## Sourcing real correction letters (training data)

The training scaffold (`python -m lapc_corrections.training`) learns which curated rows co-occur
with which project features. The repo ships only `sample_letters/` (three **synthetic** letters).
Real letters are collected by the developer and **kept out of git** in the gitignored `work/`
directory:

* **Public LADBS correction sheets and Information Bulletins** (`ladbs.org`): the generic item
  wording and section references; these are the first source for new rows in the table.
* **ePlanLA case records**: correction letters for a specific case are obtained **only with the
  applicant's written consent**, downloaded manually by the applicant or the developer with the
  applicant's credentials. ePlanLA is **never automated** (no scripted log-in, no scraping), and
  ZIMAS is never scraped.
* **Design partners**: architects and expediters who share their own correction letters under a
  data-use agreement.

### Anonymisation

Before a letter enters `work/`, remove or replace the project address, APN, permit and case
numbers, the applicant / owner / designer names and contact details, and any plan-check engineer
name. The `normalise` stage applies regex redaction (`[address]`, `[apn]`, `[permit]`, `[case]`,
`[email]`, `[phone]`, `[redacted]`, `[name]`) as a second pass, but **regexes are not a substitute
for reading the letter**: review `items.jsonl` before the data leaves your machine. Keep only the
correction items and their cited sections; drop plan sheets and attachments.

### Workflow

```sh
cd packages/corrections
.venv/bin/python -m lapc_corrections.training ingest --in /path/to/anonymised/letters
.venv/bin/python -m lapc_corrections.training normalise
.venv/bin/python -m lapc_corrections.training label      # review needs_review items by hand
.venv/bin/python -m lapc_corrections.training fit        # --model frequency|sklearn|auto
.venv/bin/python -m lapc_corrections.training evaluate   # precision@k on the held-out letters
```

Point `LAPC_CORRECTIONS_MODEL` at the saved `model.json` to let the API add `source: model` rows
(`lapc_corrections.model_predictions`). The model only ranks ids that exist in the curated table,
so it can never show a correction without a citation.
