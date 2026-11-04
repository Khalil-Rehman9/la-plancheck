# Contributing

Thanks for helping build la-plancheck. This page covers the conventions, how to add a rule, a
dataset, an extracted fact type or a correction, how to run the tests, and the one rule about
product copy that has no exceptions.

Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first; it explains why decisions are made by
versioned YAML rules and Python, never by the model.

## Setup

```bash
git clone https://github.com/Khalil-Rehman9/la-plancheck.git && cd la-plancheck
cp .env.example .env
make dev-lite        # fixtures, no Docker; or `make dev` for PostGIS + Redis
```

Python is one uv workspace: root `pyproject.toml`, one `.venv`, one `uv.lock`. Do not run
`uv sync` / `uv add` / `pip install` inside a sub-package. **Dependency rule:** declare every
import in the owning package's `pyproject.toml` `dependencies` with a conservative floor version
(`apps/api`, `packages/rules`, `packages/geo`, `packages/extract` or `packages/corrections`); the
integrator (or you, when you are the only person working in the checkout) runs `uv sync` **once**
at the root so `uv.lock` is updated, and both are committed. Several people building in parallel
never run `uv sync` in a shared venv - anything that is imported but not declared disappears at
the next sync. Web dependencies live in `apps/web/package.json`; **only the web builder runs
`pnpm add` / `pnpm install`**, from `apps/web` (the install is not safe to run from two places at
once, and `pnpm-lock.yaml` must change in one place).

## Branches and commits

* Work on a branch off `main`: `feat/<topic>`, `fix/<topic>`, `docs/<topic>`, `rules/<pack>-<topic>`,
  `data/<dataset>`. Keep one change per branch.
* Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/):
  `feat(rules): add RS lot-coverage rule (LAMC 12.07.1 C)`, `fix(geo): drop zoning slivers under 2%`,
  `docs: describe fixture mode`. Scopes: `rules`, `geo`, `extract`, `corrections`, `api`, `web`,
  `infra`, `docs`, `ci`.
* A rule change always names the section it implements in the subject or body, and the body says
  whether the number was checked against the published code text.
* Open a pull request against `main`. CI must be green (`ruff check`, `ruff format --check`, `pytest`,
  `pnpm typecheck`, `pnpm lint`, `pnpm test`, `pnpm build`). Rebase rather than merge `main` into a
  branch; squash-merge when the PR lands.
* Never commit `.env`, API keys, downloaded data (`data/raw/`, `data/cache/`), uploaded drawings
  or the dev SQLite database (`data/uploads/`, `data/*.sqlite3`), generated or real benchmark sets
  and reports (`benchmarks/synthetic/`, `benchmarks/real/`, `benchmarks/reports/`) or correction
  letters (`packages/corrections/lapc_corrections/data/work/`); all are gitignored. Real drawing
  sets and letters are customer data and stay on your machine, anonymised.

## Code quality

* Python 3.12, type hints everywhere, docstrings on public functions and modules, no dead code, no
  placeholder TODOs for things that can be finished in the same change.
* `make lint` (ruff check + ruff format --check + eslint) and `make fmt` (ruff format + autofix).
  Ruff settings are in the root `pyproject.toml` (line length 100, rules E/F/I/B/UP/W).
* TypeScript strict; shadcn/ui components are checked into `apps/web/components/ui` and edited
  there, not regenerated over.
* Anything that could not be verified live (a service URL, a code number, a field name) is marked
  as such in a code comment and in the pull request. Never fake a live result or mark something
  verified that was not.
* Do not copy code, rule packs, UI or branding from Archistar or any other commercial tool.

## Adding a rule

The full guide is [docs/RULES_AUTHORING.md](docs/RULES_AUTHORING.md). In short:

1. Find the LAMC (or Government Code) section and read it on American Legal Publishing. The rule must
   cite it: `citation: {code: LAMC, section: "12.21 C.1(g)", title: ..., url: ...}`.
2. Add the rule to `packages/rules/la_city/residential_zoning.yaml` (or a new pack): `id`, `title`,
   `applies_to` (`zones` plus optional `hillside_area`, `hcr`, `height_district`,
   `near_major_transit` conditions), `category`, `check` (one of the registered check names),
   `params`, `citation`, `explanation` in plain English for an architect or owner (never "approved"
   or "compliant"), `effective_date`, `review_status`. The schema is `lapc_rules.models.Rule`
   (`extra="forbid"`, so a misspelled field fails at load time).
3. If the rule needs a new kind of check, add a `@register_check("<name>")` function in
   `packages/rules/lapc_rules/checks.py` with a unit test for `pass`, `fail`, `not_applicable` and
   `needs_info`.
4. Add a test under `packages/rules/tests/` that pins the number and the citation, and update the
   envelope tests if a new `EnvelopeItem` key appears. Keys the API and web rely on are listed in
   `docs/dev/PHASE1_CONTRACTS.md`; do not rename them.
5. Versioning: never edit a published pack version in place. Bump `version` and `effective_date`,
   move the previous file to `packages/rules/la_city/archive/`.
6. `review_status: verified` only when you compared the number with the published code text and
   recorded the ordinance; otherwise `needs_verification`.
7. Run `uv run python -m lapc_rules validate packages/rules/la_city` and
   `uv run pytest packages/rules -q`.

## Adding a dataset

The full guide is [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md). In short:

1. Confirm the layer is published under terms that allow our use (open data with attribution, or
   runtime-only query). Record the licence text or name in the entry. Never add a source that
   forbids automated access (ZIMAS is the standing example).
2. Add an entry to `packages/geo/lapc_geo/datasets.yaml`: `key` (becomes table `geo.<key>` and
   fixture `fixtures/<key>.geojson`), `title`, `publisher`, `portal_url`, `service_url` (ArcGIS REST
   layer), `search_terms`, `geometry`, `fields`, `role`, `flag_key` (overlays/hazards drive exactly
   one report flag), `license`, `redistribution`, `refresh`, `notes`. Leave
   `service_url_verified: false` until `uv run python -m lapc_geo.catalog --verify` passes on a
   connected machine.
3. If it drives a new flag, add a `FlagSpec` (label, severity, yes/no/unknown explanations, impact,
   citation) to `FLAG_SPECS` in `apps/api/lapc_api/services/flags.py` and the key to `FLAG_ORDER`
   there (a catalogue key without a spec still gets a generic info flag, but with no citation
   or tailored explanation), and the corresponding `SiteFacts` field in `lapc_rules` if a rule depends on it.
4. Record a fixture: add features covering the three test sites to `packages/geo/fixtures/<key>.geojson`
   (hand-built is acceptable if marked unverified in `fixtures/sites.json`; `make record-fixtures`
   replaces it from the live service) and extend `sites.json` expected values.
5. Add the entry to the table in `docs/DATA_SOURCES.md`.
6. Run `uv run pytest packages/geo -q`; with a local database, `make infra && uv run python -m
   lapc_geo.load --dataset <key>` exercises the loader for real.

## Adding a fact type (drawing extraction)

The full guide is [docs/EXTRACTION.md](docs/EXTRACTION.md) section 5. In short: add the
`FactSpec` to `FACT_SPECS` in `packages/rules/lapc_rules/findings.py` (label and unit are what
every surface displays); add the key to `CHECK_FACT_KEYS` for each check that reads it (this is
what fills `sheet_refs`, `fact_keys` and the markups) and extend the check with pass / fail /
needs_info / not_applicable tests; write the extractor in `packages/extract/lapc_extract/facts.py`
with the documented confidence formula; add its threshold to `DEFAULT_THRESHOLDS`; teach
`synth.py` to print the fact and write it into the truth sidecar; check the benchmark tolerance in
`benchmark.py`; add the label to `apps/web/lib/plancheck.ts` (web builder). Below its threshold a
fact is `needs_info`, never guessed, and a check that cannot read a fact reports `needs_info`.
Run `LAPC_DATA_MODE=fixtures uv run pytest -q packages/rules packages/extract`, then
`make synth && make benchmark` and look at the new row.

## Adding a correction ("Commonly cited for projects like this")

The table is `packages/corrections/lapc_corrections/data/corrections.yaml`; the content rules and
the verification step are in `packages/corrections/lapc_corrections/data/README.md`. In short:

1. Add a row with a unique `correction_id` (`zon.<topic>.<slug>`), a `topic` from the fourteen
   topics, `text` phrased as LADBS / City Planning phrase it ("show", "dimension", "provide",
   "obtain clearance"; never "approved" / "compliant"), an LAMC or Gov. Code `citation`
   (never a building-code section: CBC/CRC/ICC text is copyrighted and out of scope),
   `project_types`, `triggered_by` names from `lapc_corrections.TRIGGER_NAMES` (`always` for
   rows that apply to every project of those types), `frequency`, `source: curated`,
   `review_status: needs_verification` unless you compared it with the published text and record
   the ordinance / Information Bulletin in `notes`.
2. Bump the table `version` / `effective_date`; never edit a published version in place.
3. `uv run pytest packages/corrections -q` - the loader checks the citation family, the forbidden
   words, the building-code token ban, unique ids and that every topic has a row.
4. A correction is **never** a finding. The API renders rows under "Commonly cited for projects
   like this" and never maps one to a `Finding`; findings come from `lapc_rules.run_checks` only.

Real correction letters for the training scaffold are collected with consent, anonymised and kept
in the gitignored `data/work/`; ePlanLA is never automated.

## Running tests

```bash
make test-py                                  # all Python tests, fixture data mode
make test-web                                 # typecheck + lint + vitest
make test                                     # both
uv run pytest packages/rules -q               # one package
uv run pytest apps/api -q -k feasibility      # one test selection
uv run pytest apps/api -q -m redis            # Celery-mode job tests (need Redis at REDIS_URL)
LAPC_LIVE=1 ANTHROPIC_API_KEY=... uv run pytest -q -m live   # the live Claude runs (summary agent, vision backend)
make e2e                                      # browser end-to-end of /plancheck (API + web must be running)
```

* Every test must pass offline. Network calls are mocked or replayed from fixtures; the Claude Agent
  SDK is monkeypatched in agent tests; the Claude vision backend gets a fake client; Stripe
  webhooks are signed locally; the Clerk JWKS is served by `httpx.MockTransport`; S3 uses
  `botocore.stub.Stubber`.
* Markers (root `pyproject.toml`): `@pytest.mark.postgis` tests need `DATABASE_URL` (CI provides a
  PostGIS service; the application-database suite runs there against a scratch schema) and skip
  cleanly when it is unreachable. `@pytest.mark.redis` tests need Redis at `REDIS_URL` (CI
  provides `redis:7-alpine`; they use database `/1`) and skip with a clear reason when
  `redis.Redis.from_url(...).ping()` fails. `@pytest.mark.live` tests are skipped by the root
  `conftest.py` unless `LAPC_LIVE=1`; they run the real Claude agent / vision model and also need
  `ANTHROPIC_API_KEY`. GeoHub / Census are reached by `make record-fixtures`, not by any test.
* API tests are hermetic: `apps/api/tests/conftest.py` pins `LAPC_APP_DB=sqlite`,
  `LAPC_STORAGE=local`, `LAPC_JOBS_MODE=inline`, `LAPC_AUTH_MODE=none`, `LAPC_BILLING_MODE=off`,
  `LAPC_VISION_BACKEND=deterministic` in a temp dir and unsets every key. A test that needs another
  mode builds its own `Settings(...)` and `create_app`.
* Fixture mode knows three addresses only (see `packages/geo/fixtures/sites.json`); integration tests
  use those. The synthetic drawing sets are generated at test time into `tmp_path`.
* The browser end-to-end script (`apps/web/e2e/plancheck.e2e.mjs`) is not part of `pnpm test` or
  CI; run it locally and keep its screenshots out of pull requests unless they changed on purpose.

## Copy: never claim approval

Every piece of text a user can read, in the UI, the API, the summary prompt, the docs and marketing,
follows this rule:

* The product performs a **pre-check**. It never "approves", "passes", "clears", "certifies" or finds
  a project "compliant". Findings are "consistent with" or "appears to exceed" a cited limit, and
  the report says which rule and which section.
* Every report carries the disclaimer: *"Pre-check, not approval. Zoning and hazard data come from
  public GIS layers and may be out of date or generalized. Verify with LADBS and Los Angeles City
  Planning (ZIMAS) before relying on this report."* Plan-check reports carry
  `PLANCHECK_DISCLAIMER` (same opening, plus "Facts were extracted from the uploaded drawings by
  software and may be wrong or incomplete"). Do not shorten or hide either. The disclaimer appears
  in every API report (`disclaimer`), in the footer of **every page** of every PDF, and at the top
  and bottom of every web page and printed view.
* Final determinations are made by LADBS and Los Angeles City Planning. Submission to ePlanLA is done
  by a licensed professional; we never say we submit, and no code path automates ePlanLA. ZIMAS is
  never scraped.
* Numbers come with their citation. If a number has no rule behind it, it does not appear. A
  finding always carries `rule_id`, `citation` and `sheet_refs`; a "commonly cited" correction is
  context, never a finding.
* The Claude prompts (summary writers, vision backend) forbid "approved" and "compliant"
  (`FORBIDDEN_WORDS` in `lapc_api.agent.prompts` applies to every generated text); a change to a
  prompt needs a test that the words do not appear in the mocked output path. The corrections
  loader rejects any row whose text uses them.
* Building code text (CBC / CRC / ICC, Title 24) is copyrighted and is not written into this
  repository in any form; Phase 3 is gated on an ICC licence.

Pull requests that add or change user-facing copy should quote the new text in the description so
the reviewer can check it against this rule.
