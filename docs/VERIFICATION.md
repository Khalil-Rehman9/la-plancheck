# Not verified in the build environment

la-plancheck Phase 2 was built in an environment that could reach PyPI, npm, GitHub and
fonts.googleapis.com only. Everything else (Anthropic, Stripe, Clerk, AWS S3, Sentry, Langfuse, LA
GeoHub / ArcGIS / Census / Nominatim, American Legal Publishing, a Docker daemon) was blocked or
absent. Per the product principles, **nothing that could not be verified there is claimed
verified**: the code is written against the real services with mode switches, every test passes
offline with fixtures, mocks or local adapters, and each item below says what was *not* exercised
and the exact command a developer runs to exercise it.

The verified parts: the whole Python suite in fixture mode (`LAPC_DATA_MODE=fixtures
.venv/bin/pytest -q`), the `postgis`-marked tests against the local Postgres 16 / PostGIS 3.4
cluster, the deterministic extraction benchmark on the synthetic corpus
(`docs/EXTRACTION.md` section 7), `ruff`, YAML loading of `docker-compose.yml` and the CI
workflow, `make -n` of every target, and the web `typecheck` / `lint` / `test` / `build`. All of
this is a **pre-check, not approval**; the determinations are made by LADBS and Los Angeles City
Planning. ePlanLA submission is never automated and ZIMAS is never scraped; no CBC/CRC/ICC text is
in the repository (Phase 3 is gated on an ICC licence).

| item | why not verified here | command on a developer machine |
|---|---|---|
| Claude vision backend (`ClaudeVisionBackend`) | no Anthropic access, no key; tested with a fake client and one `live`-marked test | `LAPC_LIVE=1 ANTHROPIC_API_KEY=... .venv/bin/pytest packages/extract -q -m live` then `.venv/bin/python -m lapc_extract.benchmark --sets benchmarks/synthetic --backend claude --out benchmarks/reports/$(date +%F)-claude.md` |
| Claude plan-check summary (`ClaudeAgentPlanCheckSummaryWriter`) and the Phase 1 summary agent | same; `claude_agent_sdk.query` is monkeypatched in tests | `LAPC_LIVE=1 ANTHROPIC_API_KEY=... .venv/bin/pytest apps/api -q -m live` |
| Stripe checkout + webhook (`LAPC_BILLING_MODE=stripe`) | Stripe blocked; tests monkeypatch `stripe.checkout.Session.create` and sign the webhook locally | `stripe listen --forward-to localhost:8000/billing/webhook` with `LAPC_BILLING_MODE=stripe STRIPE_SECRET_KEY=... STRIPE_WEBHOOK_SECRET=... STRIPE_PRICE_ID=...` set, then `POST /billing/checkout`, complete the purchase and run a job |
| Clerk JWT verification (`LAPC_AUTH_MODE=clerk`) and the web account menu | Clerk blocked; the JWKS is served by `httpx.MockTransport` in tests; the Clerk JS SDK is not installed in `apps/web` | `LAPC_AUTH_MODE=clerk CLERK_JWKS_URL=... CLERK_ISSUER=... make api`, then `curl -H "Authorization: Bearer <real session token>" localhost:8000/me`; add the Clerk script to `apps/web/app/layout.tsx` and set `NEXT_PUBLIC_AUTH_MODE=clerk` (see `apps/web/README.md`) |
| Authenticated downloads / rasters in Clerk mode | `<a download>`, `<img>` and PDF.js range requests cannot carry a bearer header the way `fetch` does | needs cookie auth or signed URLs for `/file`, `/sheets/{n}.png`, `/report.pdf`, `/report.json`; confirm in the browser after the Clerk step above |
| S3 storage (`LAPC_STORAGE=s3`) | no AWS; tests use `botocore.stub.Stubber` | `LAPC_STORAGE=s3 LAPC_S3_BUCKET=... LAPC_S3_REGION=... .venv/bin/python -m lapc_api.plancheck benchmarks/synthetic/single_family_01.pdf --address "605 S Irving Blvd, Los Angeles, CA 90005"` and check the keys under `plancheck/jobs/<id>/` in the bucket |
| Sentry / Langfuse | blocked; `sentry_sdk.init` is monkeypatched, Langfuse falls back to a no-op recorder (the `langfuse` package is an optional extra) | set `SENTRY_DSN` / `LANGFUSE_PUBLIC_KEY` `LANGFUSE_SECRET_KEY` `LANGFUSE_HOST`, `uv sync --extra observability` (apps/api), run a job, check both dashboards |
| Docker images, compose `full` profile, `worker` service | no Docker daemon; `docker-compose.yml` was only loaded with `yaml.safe_load`; `apps/api/Dockerfile` and `apps/web/Dockerfile` were never built | `docker compose --profile full up --build`, then open `http://localhost:3000/plancheck`, upload a set and watch `docker compose logs worker` |
| Celery-mode jobs end to end (`LAPC_JOBS_MODE=celery`) | Redis is available locally and the `redis`-marked test is specified to run against it (`redis://localhost:6379/1`); the in-process `start_worker` test exercises the task, not a separate worker process | `LAPC_JOBS_MODE=celery make api` in one terminal, `make worker` in another, upload at `/plancheck`; or `LAPC_DATA_MODE=fixtures .venv/bin/pytest -q apps/api -m redis` |
| Real LADBS benchmark sets | not available (private); the `--real` path was exercised with a synthetic set copied into the `benchmarks/real/<id>/` layout | add anonymised sets per `benchmarks/README.md` / `docs/EXTRACTION.md` section 8, then `.venv/bin/python -m lapc_extract.benchmark --sets benchmarks/synthetic --real benchmarks/real --backend deterministic --out benchmarks/reports/$(date +%F).md` |
| Extraction thresholds | tuned on the synthetic corpus only | after the real-set run, adjust `LAPC_EXTRACT_THRESHOLDS` (or `DEFAULT_THRESHOLDS`) and re-run the benchmark; every change must keep "illegible facts reported as needs_info" at 1.000 |
| Correction model on real letters | no letters; the frequency model was fitted on three synthetic letters (precision@5 = 0.0 on the single held-out letter, which only proves the pipeline runs) | `.venv/bin/python -m lapc_corrections.training ingest --in <letters>/ && .venv/bin/python -m lapc_corrections.training normalise && ... label && ... fit && ... evaluate --k 5`, then `LAPC_CORRECTIONS_MODEL=<work>/model.json` |
| scikit-learn path of the correction model (`SklearnModel.fit`) | scikit-learn is not installed (optional extra `ml`) | `uv sync --extra ml` (packages/corrections), `.venv/bin/pytest -q packages/corrections -k sklearn`, `python -m lapc_corrections.training fit --model sklearn` |
| LAMC citations in the curated corrections table (65 rows) and in the rule pack | American Legal Publishing blocked; every row is `review_status: needs_verification` | review each row against the published LAMC text and set `review_status: verified` with the ordinance / Information Bulletin in `notes` (`packages/corrections/lapc_corrections/data/README.md`, `docs/RULES_AUTHORING.md`) |
| GIS catalogue service URLs and fixture expected values (Phase 1) | GeoHub / County / Census blocked | `uv run python -m lapc_geo.catalog --verify --discover`, `make record-fixtures` |
| Browser end-to-end run (`apps/web/e2e/plancheck.e2e.mjs`) in your environment | it ran in the build environment against the inline API (screenshots in `apps/web/e2e/screenshots/`) but is not part of `pnpm test` or CI | start the inline API and the web dev server as in `apps/web/README.md`, then `make e2e` |
| `uv.lock` for the new workspace members | builders never run `uv sync` in the shared venv; the lockfile is updated once by the integrator | `uv lock && uv sync` at the repo root, commit `uv.lock`, then CI's `uv sync` installs from it |

When an item is verified, record it in the pull request (what was run, against which account /
model / region) and remove or amend the row. Do not mark anything verified on the strength of a
test that stubs the service.
