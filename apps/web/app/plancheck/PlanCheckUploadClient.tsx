"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Coins,
  FileText,
  Loader2,
  UploadCloud,
  UserCircle2,
  X,
} from "lucide-react";

import { DisclaimerBanner, NoticeBar } from "@/components/report/DisclaimerBanner";
import { networkErrorHint } from "@/components/report/ReportError";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  ApiError,
  apiErrorTitle,
  createCheckout,
  createPlanCheckJob,
  fetchJobs,
  fetchMe,
} from "@/lib/api";
import { authMode, billingMode, DEV_TOKEN_STORAGE_KEY } from "@/lib/auth";
import { EXAMPLE_SITES } from "@/lib/examples";
import {
  formatBytes,
  JOB_STEP_LABELS,
  PLANCHECK_DISCLAIMER,
  PROJECT_TYPE_LABELS,
  PROJECT_TYPES,
  type JobStatus,
  type MeResponse,
  type ProjectType,
} from "@/lib/plancheck";
import { formatDateTime, normalizeApn } from "@/lib/zoning";
import { cn } from "@/lib/utils";

export const DEFAULT_UPLOAD_MAX_MB = 60;
const ACCEPTED_EXTENSIONS = [".pdf", ".dxf"];

/** `NEXT_PUBLIC_UPLOAD_MAX_MB` (default 60), mirroring the API's `LAPC_UPLOAD_MAX_MB`. */
export function uploadMaxMb(): number {
  const raw = Number(process.env.NEXT_PUBLIC_UPLOAD_MAX_MB);
  return Number.isFinite(raw) && raw > 0 ? raw : DEFAULT_UPLOAD_MAX_MB;
}

/** Client-side file check mirroring the API's 400 / 413 codes; null when the file is acceptable. */
export function validateFile(
  file: Pick<File, "name" | "size">,
  maxMb = uploadMaxMb(),
): { code: "unsupported_file_type" | "upload_too_large"; message: string } | null {
  const lower = file.name.toLowerCase();
  if (!ACCEPTED_EXTENSIONS.some((ext) => lower.endsWith(ext))) {
    return {
      code: "unsupported_file_type",
      message: `"${file.name}" is not a PDF or DXF. Export the set as a vector PDF (or DXF); DWG is not supported.`,
    };
  }
  if (file.size > maxMb * 1024 * 1024) {
    return {
      code: "upload_too_large",
      message: `"${file.name}" is ${formatBytes(file.size)}; the limit is ${maxMb} MB. Flatten or split the set.`,
    };
  }
  return null;
}

type Locator = "address" | "apn";

interface SubmitError {
  code: string;
  message: string;
  status?: number;
}

const WHAT_HAPPENS = [
  ["Sheets are sorted", "Site plan, floor plans, elevations, sections and area tables are identified."],
  ["Facts are read", "Lot area, footprint, floor area, height, setbacks, stories, parking and units, each with a confidence and a sheet reference."],
  ["Rules decide", "Each fact is checked against the LAMC for the parcel's zone. Unclear facts are marked needs info, never guessed."],
  ["You get a marked-up report", "Findings on the sheets, a PDF, and the correction items plan checkers often write for projects like yours."],
] as const;

/** Upload form: drawing set, site, project -> `POST /plancheck/jobs` -> job page. */
export function PlanCheckUploadClient() {
  const router = useRouter();
  const billing = billingMode();
  const auth = authMode();
  const maxMb = uploadMaxMb();

  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [locator, setLocator] = useState<Locator>("address");
  const [address, setAddress] = useState("");
  const [apn, setApn] = useState("");
  const [projectType, setProjectType] = useState<ProjectType | "">("");
  const [includeSummary, setIncludeSummary] = useState(true);
  const [error, setError] = useState<SubmitError | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [me, setMe] = useState<MeResponse | null>(null);
  const [jobs, setJobs] = useState<JobStatus[] | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  // Account / credits and recent jobs are best-effort: a failure leaves the form usable.
  useEffect(() => {
    const controller = new AbortController();
    if (billing === "stripe" || auth === "clerk") {
      fetchMe({ signal: controller.signal })
        .then(setMe)
        .catch(() => setMe(null));
    }
    fetchJobs(8, { signal: controller.signal })
      .then(setJobs)
      .catch(() => setJobs(null));
    return () => controller.abort();
  }, [billing, auth]);

  function pick(candidate: File | null | undefined) {
    setError(null);
    if (!candidate) return;
    const problem = validateFile(candidate, maxMb);
    if (problem) {
      setFile(null);
      setError(problem);
      return;
    }
    setFile(candidate);
  }

  function onDrop(e: DragEvent<HTMLElement>) {
    e.preventDefault();
    setDragging(false);
    pick(e.dataTransfer.files?.[0]);
  }

  const apnNormalised = normalizeApn(apn);
  const locatorValid = locator === "address" ? address.trim().length > 0 : apnNormalised !== null;
  const canSubmit = !!file && locatorValid && !submitting;

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!file) return;
    const problem = validateFile(file, maxMb);
    if (problem) {
      setError(problem);
      return;
    }
    const fd = new FormData();
    fd.set("file", file, file.name);
    if (locator === "address") fd.set("address", address.trim());
    else if (apnNormalised) fd.set("apn", apnNormalised);
    if (projectType) fd.set("project_type", projectType);
    fd.set("include_summary", includeSummary ? "true" : "false");
    setSubmitting(true);
    setError(null);
    try {
      const created = await createPlanCheckJob(fd);
      router.push(`/plancheck/${encodeURIComponent(created.job_id)}`);
    } catch (err) {
      setSubmitting(false);
      if (err instanceof ApiError) setError({ code: err.code, message: err.message, status: err.status });
      else setError({ code: "unexpected_error", message: err instanceof Error ? err.message : String(err) });
    }
  }

  async function buyCredits() {
    setError(null);
    try {
      const checkout = await createCheckout();
      window.location.assign(checkout.checkout_url);
    } catch (err) {
      if (err instanceof ApiError) setError({ code: err.code, message: err.message, status: err.status });
      else setError({ code: "unexpected_error", message: String(err) });
    }
  }

  return (
    <div className="space-y-10">
      <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_320px] lg:gap-16">
        <div className="min-w-0">
          <NoticeBar text={PLANCHECK_DISCLAIMER} />

          <header className="mt-8">
            <p className="text-xs font-medium tracking-wider text-muted-foreground uppercase">
              City of Los Angeles · residential zoning
            </p>
            <h1 className="mt-1.5 text-[28px] font-semibold tracking-tight leading-9">
              Pre-check a drawing set
            </h1>
            <p className="mt-2 max-w-prose text-sm leading-6 text-muted-foreground">
              Upload a PDF or DXF set. The facts are read from the sheets, deterministic rules check
              each one against the LAMC, and the findings are marked on the drawings.
            </p>
          </header>

          <form onSubmit={onSubmit} className="mt-8 space-y-9" noValidate>
            <Step n={1} title="Drawing set" hint={`PDF or DXF, up to ${maxMb} MB. Vector PDFs exported from CAD read best; scanned sets need the vision backend.`}>
              <input
                ref={inputRef}
                id="plancheck-file"
                name="file"
                type="file"
                accept=".pdf,.dxf,application/pdf,image/vnd.dxf"
                className="sr-only"
                onChange={(e) => pick(e.target.files?.[0])}
                aria-label="Drawing set (PDF or DXF)"
              />
              {file ? (
                <div
                  className="flex items-center gap-3 rounded-xl border bg-card px-4 py-3"
                  data-selected-file={file.name}
                  data-dropzone
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragging(true);
                  }}
                  onDragLeave={() => setDragging(false)}
                  onDrop={onDrop}
                >
                  <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-muted">
                    <FileText className="size-4 text-muted-foreground" aria-hidden="true" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{file.name}</p>
                    <p className="text-xs text-muted-foreground">{formatBytes(file.size)}</p>
                  </div>
                  <Button type="button" variant="outline" size="sm" onClick={() => inputRef.current?.click()}>
                    Change
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    onClick={() => setFile(null)}
                    aria-label="Remove file"
                  >
                    <X aria-hidden="true" />
                  </Button>
                </div>
              ) : (
                <div
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragging(true);
                  }}
                  onDragLeave={() => setDragging(false)}
                  onDrop={onDrop}
                  className={cn(
                    "flex flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors",
                    dragging ? "border-primary bg-primary/5" : "border-border bg-card hover:border-foreground/30",
                  )}
                  data-dropzone
                >
                  <span className="grid size-10 place-items-center rounded-full bg-muted">
                    <UploadCloud className="size-5 text-muted-foreground" aria-hidden="true" />
                  </span>
                  <div>
                    <p className="text-sm font-medium">Drop the drawing set here</p>
                    <p className="mt-0.5 text-xs text-muted-foreground">or</p>
                  </div>
                  <Button type="button" variant="outline" size="sm" onClick={() => inputRef.current?.click()}>
                    Choose a file
                  </Button>
                </div>
              )}
            </Step>

            <Step n={2} title="Site" hint="The parcel the drawings belong to. Zoning comes from public GIS layers; ZIMAS is never scraped.">
              <div className="flex flex-col gap-2 sm:flex-row">
                <div
                  role="group"
                  aria-label="Locate the site by address or APN"
                  className="flex h-9 shrink-0 self-start rounded-lg bg-muted p-0.5 text-sm"
                >
                  {(["address", "apn"] as const).map((opt) => (
                    <button
                      key={opt}
                      type="button"
                      data-locator={opt}
                      aria-pressed={locator === opt}
                      onClick={() => setLocator(opt)}
                      className={cn(
                        "rounded-md px-3 transition-colors",
                        locator === opt
                          ? "bg-card font-medium shadow-sm"
                          : "text-muted-foreground hover:text-foreground",
                      )}
                    >
                      {opt === "address" ? "Address" : "APN"}
                    </button>
                  ))}
                </div>
                {locator === "address" ? (
                  <div className="min-w-0 flex-1">
                    <Label htmlFor="plancheck-address" className="sr-only">
                      Street address in the City of Los Angeles
                    </Label>
                    <Input
                      id="plancheck-address"
                      name="address"
                      value={address}
                      onChange={(e) => setAddress(e.target.value)}
                      placeholder="Street address in the City of Los Angeles"
                      autoComplete="street-address"
                      required
                    />
                  </div>
                ) : (
                  <div className="min-w-0 flex-1">
                    <Label htmlFor="plancheck-apn" className="sr-only">
                      Assessor parcel number
                    </Label>
                    <Input
                      id="plancheck-apn"
                      name="apn"
                      value={apn}
                      onChange={(e) => setApn(e.target.value)}
                      placeholder="Assessor parcel number, e.g. 5503-016-001"
                      inputMode="numeric"
                      aria-invalid={apn.trim().length > 0 && apnNormalised === null}
                      required
                    />
                    {apn.trim().length > 0 && apnNormalised === null && (
                      <p className="mt-1 text-xs text-destructive">Use the 4-3-3 form, e.g. 5503-016-001.</p>
                    )}
                  </div>
                )}
              </div>
              {locator === "address" && (
                <p className="mt-2 flex flex-wrap items-center gap-x-1 text-xs text-muted-foreground">
                  Try
                  {EXAMPLE_SITES.map((site, i) => (
                    <span key={site.id}>
                      <button
                        type="button"
                        className="font-medium text-foreground/80 underline-offset-4 hover:underline"
                        onClick={() => setAddress(site.address)}
                        title={site.hint}
                      >
                        {site.name}
                      </button>
                      {i < EXAMPLE_SITES.length - 1 ? "," : ""}
                    </span>
                  ))}
                </p>
              )}
            </Step>

            <Step n={3} title="Project" hint="Optional. The project type selects which rules apply, for example the ADU standards.">
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <Label htmlFor="project-type" className="sr-only">
                    Project type
                  </Label>
                  <Select value={projectType} onValueChange={(v) => setProjectType(v as ProjectType)}>
                    <SelectTrigger id="project-type" className="w-full" data-project-type={projectType}>
                      <SelectValue placeholder="Project type: let the drawings decide" />
                    </SelectTrigger>
                    <SelectContent>
                      {PROJECT_TYPES.map((t) => (
                        <SelectItem key={t} value={t} data-project-type-option={t}>
                          {PROJECT_TYPE_LABELS[t]}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <label
                  htmlFor="include-summary"
                  className="flex h-9 cursor-pointer items-center gap-2.5 rounded-md border bg-card px-3 text-sm"
                >
                  <input
                    id="include-summary"
                    type="checkbox"
                    checked={includeSummary}
                    onChange={(e) => setIncludeSummary(e.target.checked)}
                    className="size-4 accent-primary"
                  />
                  Include the written summary
                </label>
              </div>
            </Step>

            {error && <SubmitErrorAlert error={error} billing={billing} onBuy={buyCredits} />}

            <div className="flex flex-wrap items-center gap-4 border-t pt-6">
              <Button type="submit" size="lg" disabled={!canSubmit} data-submit>
                {submitting ? <Loader2 className="animate-spin" aria-hidden="true" /> : <ArrowRight aria-hidden="true" />}
                {submitting ? "Uploading…" : "Run pre-check"}
              </Button>
              <span className="text-xs text-muted-foreground">
                Nothing is submitted to ePlanLA. A licensed professional files the application.
              </span>
            </div>
          </form>
        </div>

        <aside className="space-y-6 lg:pt-14">
          {(billing === "stripe" || auth === "clerk") && (
            <div className="flex flex-wrap items-center gap-2 rounded-xl border bg-card p-4">
              {billing === "stripe" && (
                <>
                  <span className="inline-flex items-center gap-1.5 text-sm" data-credits={me?.credits ?? ""}>
                    <Coins className="size-4 text-muted-foreground" aria-hidden="true" />
                    {me ? `${me.credits ?? 0} credit${me.credits === 1 ? "" : "s"}` : "credits …"}
                  </span>
                  <Button type="button" size="sm" variant="outline" onClick={buyCredits} className="ml-auto">
                    Buy credits
                  </Button>
                </>
              )}
              {auth === "clerk" && <AccountMenu me={me} />}
            </div>
          )}

          <section className="rounded-xl border bg-card p-5">
            <h2 className="text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
              What happens
            </h2>
            <ol className="mt-3 space-y-3.5">
              {WHAT_HAPPENS.map(([title, text], i) => (
                <li key={title} className="flex gap-3">
                  <span className="tnum mt-0.5 grid size-5 shrink-0 place-items-center rounded-full bg-muted text-[11px] font-semibold text-muted-foreground">
                    {i + 1}
                  </span>
                  <div>
                    <p className="text-sm font-medium">{title}</p>
                    <p className="mt-0.5 text-xs leading-5 text-muted-foreground">{text}</p>
                  </div>
                </li>
              ))}
            </ol>
          </section>

          {jobs && jobs.length > 0 && <RecentJobs jobs={jobs} />}
        </aside>
      </div>

      <DisclaimerBanner text={PLANCHECK_DISCLAIMER} />
    </div>
  );
}

function Step({
  n,
  title,
  hint,
  children,
}: {
  n: number;
  title: string;
  hint: string;
  children: React.ReactNode;
}) {
  return (
    <section className="grid gap-x-4 gap-y-3 sm:grid-cols-[2rem_minmax(0,1fr)]" aria-label={`${n}. ${title}`}>
      <span className="tnum hidden size-7 place-items-center rounded-full border bg-card text-xs font-semibold sm:grid">
        {n}
      </span>
      <div className="min-w-0">
        <h2 className="text-[15px] font-semibold">
          <span className="sm:hidden">{n}. </span>
          {title}
        </h2>
        <p className="mt-0.5 mb-3 text-xs leading-5 text-muted-foreground">{hint}</p>
        {children}
      </div>
    </section>
  );
}

function SubmitErrorAlert({
  error,
  billing,
  onBuy,
}: {
  error: SubmitError;
  billing: "off" | "stripe";
  onBuy: () => void;
}) {
  let hint: string | null = null;
  switch (error.code) {
    case "payment_required":
      hint =
        billing === "stripe"
          ? "Each plan check uses one credit. Buy a credit and try again; a failed job refunds its credit."
          : "The API requires credits (LAPC_BILLING_MODE=stripe) but this site was built with billing off.";
      break;
    case "unauthorized":
      hint =
        "The API requires a signed-in user (LAPC_AUTH_MODE=clerk). Sign in, or for local testing store a session token under localStorage.lapc_dev_token.";
      break;
    case "upload_too_large":
      hint = "Flatten or split the set so it stays under the upload limit.";
      break;
    case "unsupported_file_type":
      hint = "Only PDF and DXF are read. DWG files must be exported to DXF or PDF first.";
      break;
    case "validation_error":
      hint = "Give exactly one of address or APN, and a valid project type.";
      break;
    case "network_error":
      hint = networkErrorHint();
      break;
    default:
      hint = null;
  }
  return (
    <Alert variant="destructive" data-submit-error={error.code}>
      <AlertTriangle aria-hidden="true" />
      <AlertTitle>{apiErrorTitle(error.code)}</AlertTitle>
      <AlertDescription>
        <p>{error.message}</p>
        {hint && <p>{hint}</p>}
        <p className="font-mono text-xs">
          code: {error.code}
          {error.status ? ` · HTTP ${error.status}` : ""}
        </p>
        {error.code === "payment_required" && billing === "stripe" && (
          <Button type="button" size="sm" variant="outline" onClick={onBuy}>
            Buy credits
          </Button>
        )}
      </AlertDescription>
    </Alert>
  );
}

/**
 * Minimal account menu for Clerk mode. UNVERIFIED against a live Clerk session (SDK not
 * installed here, see `lib/auth.ts`); it shows what `GET /me` returned and where the dev token lives.
 */
function AccountMenu({ me }: { me: MeResponse | null }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="relative" data-account-menu>
      <Button
        type="button"
        size="sm"
        variant="outline"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="true"
      >
        <UserCircle2 aria-hidden="true" />
        {me?.email ?? me?.user_id ?? "Account"}
      </Button>
      {open && (
        <div className="absolute right-0 z-20 mt-1 w-72 rounded-md border bg-popover p-3 text-xs shadow-md">
          {me ? (
            <>
              <p className="font-medium text-foreground">{me.email ?? me.user_id}</p>
              <p className="mt-1 text-muted-foreground">
                auth {me.auth_mode} · billing {me.billing_mode}
                {me.credits !== null && ` · ${me.credits} credits`}
              </p>
            </>
          ) : (
            <p className="text-muted-foreground">Not signed in. The API answered 401 or is unreachable.</p>
          )}
          <p className="mt-2 text-muted-foreground">
            Tokens come from <span className="font-mono">window.Clerk.session.getToken()</span> when the
            Clerk script is loaded, else from{" "}
            <span className="font-mono">localStorage.{DEV_TOKEN_STORAGE_KEY}</span>.
          </p>
        </div>
      )}
    </div>
  );
}

function RecentJobs({ jobs }: { jobs: JobStatus[] }) {
  return (
    <section className="rounded-xl border bg-card p-5" data-recent-jobs={jobs.length}>
      <h2 className="text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
        Recent checks
      </h2>
      <ul className="mt-2 divide-y">
        {jobs.map((j) => {
          const failed = j.status === "failed";
          const running = j.status !== "done" && !failed;
          return (
            <li key={j.job_id} className="py-2.5">
              <Link
                href={`/plancheck/${encodeURIComponent(j.job_id)}`}
                className="group block min-w-0"
              >
                <span className="flex items-center gap-2">
                  <span
                    className={cn(
                      "size-1.5 shrink-0 rounded-full",
                      failed ? "bg-fail" : running ? "bg-warn" : "bg-pass",
                    )}
                    aria-hidden="true"
                  />
                  <span className="truncate text-sm font-medium group-hover:underline">
                    {j.input.address ?? j.input.apn ?? j.input.filename}
                  </span>
                </span>
                <span className="mt-0.5 block truncate pl-3.5 text-xs text-muted-foreground">
                  {j.input.filename} ·{" "}
                  {failed ? "failed" : running ? JOB_STEP_LABELS[j.progress.step] ?? j.status : formatDateTime(j.created_at)}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
