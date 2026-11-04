# LA PlanCheck — web

Next.js 15 (app router) UI for the LA PlanCheck API. **Pre-check, not approval.** Every page says
so at the top and the bottom, and no page calls a project "approved" or "compliant".

```bash
pnpm install
cp .env.example .env.local      # NEXT_PUBLIC_API_URL, NEXT_PUBLIC_MAP_STYLE, NEXT_PUBLIC_AUTH_MODE, ...
pnpm dev                        # http://localhost:3000
pnpm typecheck && pnpm lint && pnpm test && pnpm build
```

## Pages

| route | what it does |
|---|---|
| `/` | address / APN form with the three example sites (Phase 1) |
| `/report?address=\|apn=` | site feasibility report (Phase 1) with "Download JSON", "Print view", "Print" |
| `/report/print?address=\|apn=` | print-optimised feasibility view: tables only, no map or site chrome, disclaimer top and bottom, `@media print` page breaks, "Server PDF" link to `GET /feasibility/report.pdf` |
| `/plancheck` | upload a drawing set (PDF or DXF, drop zone or file picker, client-side size check against `NEXT_PUBLIC_UPLOAD_MAX_MB`, default 60), address or APN, optional project type, then `POST /plancheck/jobs` and redirect to the job page |
| `/plancheck/{job_id}` | polls `GET /plancheck/jobs/{id}` (1 s, 1 s, 2 s, 3 s, then 5 s; pauses while the tab is hidden; `timed_out` after 10 min), shows the pipeline step and progress, an error card with the code on `failed`, and the report on `done` |
| `/datasets` | dataset catalogue (Phase 1) |

The plan-check report page shows: the **sheet viewer** (PDF.js renders the uploaded page into a
canvas; DXF sets show the server raster; an SVG overlay draws the report's markups; sheet tabs with
kind badges, a thumbnail strip, zoom 50-200 %, hover / click a markup to see what was read there;
`?sheet=n&finding=f-003` deep links; without `?sheet=` the viewer opens on the page with the most
markups), the **findings** (status filter chips with counts, measured vs limit, message,
citation chip, sheet-reference buttons that jump the viewer), the **facts** read from the drawings
(value, confidence bar, method, source sheet; `needs_info` rows are marked "not guessed"),
**commonly cited** correction items ("These are not findings."), the written summary, and the
Phase 1 site-feasibility report in a collapsed section.

## Library code (covered by `pnpm test`, vitest)

- `lib/api.ts`: typed client. Phase 1 `POST /feasibility` plus `createPlanCheckJob`, `fetchJob`,
  `fetchJobs`, `fetchMe`, `createCheckout`, the URL builders (`jobSheetPngUrl`, `jobFileUrl`,
  `jobReportPdfUrl`, `jobReportJsonUrl`, `feasibilityPdfUrl`) and `absoluteApiUrl` (prefixes
  `NEXT_PUBLIC_API_URL` to the root-relative `links.*` / `thumbnail_url` / `raster_url` /
  `source.file_url` the API returns). `parseApiError` maps every contract code
  (`unsupported_file_type`, `upload_too_large`, `payment_required`, `unauthorized`,
  `job_forbidden`, `job_not_found`, `job_not_done`, `sheet_not_found`, `billing_disabled`).
- `lib/plancheck.ts`: TypeScript types mirroring `docs/dev/PHASE2_CONTRACTS.md` section 6.2
  field for field, the pinned `FACT_SPECS` label table, `summariseStats`.
- `lib/markups.ts` (`toViewport`, `markupsForPage`, `pageWithMostMarkups`, colours),
  `lib/findings.ts` (group / count / sort / filter / per-sheet), `lib/polling.ts` (pure state
  machine), `lib/zoning.ts` (Phase 1 display helpers), `lib/auth.ts` (token source).
- `lib/__fixtures__/plancheck_report.sample.json` is a copy of the architect's canonical sample;
  `lib/__fixtures__/sample.ts` imports it typed and the tests build against it.

shadcn/ui components live in `components/ui` (`progress`, `select`, `label`, `scroll-area`,
`dialog`, `toggle-group`, `toggle` were added from the shadcn registry; imports use the `radix-ui`
monopackage). No `next/font/google`. New dependency in Phase 2: `pdfjs-dist` 6.5.438 (worker loaded
with `new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url)`).

## Environment

| var | default | meaning |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | API base; `/api` uses the same-origin rewrite |
| `NEXT_PUBLIC_MAP_STYLE` | OpenFreeMap positron | MapLibre style for the parcel map |
| `NEXT_PUBLIC_AUTH_MODE` | `none` | `clerk` shows the account menu and sends `Authorization: Bearer` |
| `NEXT_PUBLIC_BILLING_MODE` | `off` | `stripe` shows the credits badge, "Buy credits" and the 402 explanation |
| `NEXT_PUBLIC_UPLOAD_MAX_MB` | `60` | client-side size check (the API enforces `LAPC_UPLOAD_MAX_MB`) |

## End-to-end check (`e2e/plancheck.e2e.mjs`)

Plain node + the preinstalled Playwright; not part of `pnpm test` or CI. It generates a synthetic
drawing set, uploads `single_family_01.pdf` with the Getty House address through the UI, waits for
the report (up to 180 s) and asserts: the canvas has non-blank pixels, the initially shown sheet
has >= 3 `svg [data-markup]` elements, clicking the first `[data-finding-row][data-status="fail"]`
switches to its sheet tab and its markup gets `data-highlighted="true"`, the disclaimer text
appears twice, the "Download report.pdf" link ends with `/report.pdf`. Screenshots land in
`e2e/screenshots/{upload,report,sheet}.png`.

```bash
# 1. API in inline mode (SQLite explicitly: Postgres may be up and `auto` would pick it)
cd /home/user/la-plancheck && LAPC_DATA_MODE=fixtures LAPC_GEOCODER=fixture LAPC_JOBS_MODE=inline \
  LAPC_APP_DB=sqlite LAPC_APP_SQLITE_PATH=/tmp/lapc-app.sqlite3 LAPC_STORAGE_DIR=/tmp/lapc-uploads \
  .venv/bin/uvicorn lapc_api.main:app --port 8000

# 2. web
cd /home/user/la-plancheck/apps/web && NEXT_PUBLIC_API_URL=http://localhost:8000 pnpm dev --port 3000

# 3. the check
cd /home/user/la-plancheck/apps/web && node e2e/plancheck.e2e.mjs            # real API
cd /home/user/la-plancheck/apps/web && node e2e/plancheck.e2e.mjs --api mock # stand-in API
```

`--api mock` starts `e2e/mock-api.mjs` on port 8000 instead of the real API. The mock serves the
canonical sample report, the uploaded PDF as `/file` and PNG rasters rendered with
`lapc_extract.render_sheet_png`; its facts, findings and markups are the fixture's, not an analysis
of the uploaded file. It exists so the viewer can be exercised before `POST /plancheck/jobs` is
available, and it says so in the report warnings.

## Not verified in the build environment

| item | why | how a developer verifies it |
|---|---|---|
| Clerk sign-in (`NEXT_PUBLIC_AUTH_MODE=clerk`) | the Clerk JS SDK is not installed and Clerk is unreachable here | add the Clerk script to `app/layout.tsx`, start the API with `LAPC_AUTH_MODE=clerk CLERK_JWKS_URL=... CLERK_ISSUER=...`, sign in and check the account menu shows `GET /me`. Until then `lib/auth.ts` reads `window.Clerk?.session?.getToken()` when present, else `localStorage["lapc_dev_token"]`. |
| Authenticated downloads and rasters in Clerk mode | `<a download>`, `<img>` and PDF.js range requests cannot carry a bearer header the way `fetch` does (PDF.js gets `httpHeaders`; images and downloads do not) | the API needs cookie auth or signed URLs for `/file`, `/sheets/{n}.png`, `/report.pdf`, `/report.json` in Clerk mode |
| Stripe "Buy credits" (`NEXT_PUBLIC_BILLING_MODE=stripe`) | Stripe is unreachable | start the API with `LAPC_BILLING_MODE=stripe STRIPE_*`, click "Buy credits", complete checkout, confirm the credits badge updates after the webhook |
| DXF raster path of the viewer (`<img src=raster_url>`) | exercised by unit tests on `toViewport` in `raster_px` only; no DXF set was uploaded through the UI here | upload a `--dxf` twin from `python -m lapc_extract.synth --dxf` |
