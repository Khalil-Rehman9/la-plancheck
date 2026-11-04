"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import { AlertTriangle, ArrowRight, Coins, FileUp, Loader2, UserCircle2 } from "lucide-react";

import { DisclaimerBanner } from "@/components/report/DisclaimerBanner";
import { networkErrorHint } from "@/components/report/ReportError";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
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
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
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

/** Upload form: drop zone, address / APN, project type -> `POST /plancheck/jobs` -> job page. */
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

  function onDrop(e: DragEvent<HTMLDivElement>) {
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
    <div className="space-y-6">
      <DisclaimerBanner text={PLANCHECK_DISCLAIMER} />

      <header className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
            City of Los Angeles · residential zoning
          </p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight">Pre-check a drawing set</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            Upload a PDF or DXF set. Software reads the lot area, heights, setbacks, floor area,
            parking and unit facts from the sheets; deterministic rules then check each one against
            the LAMC and mark the sheets. Below-threshold readings are reported as &quot;needs
            info&quot;, never guessed.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {billing === "stripe" && (
            <>
              <Badge variant="outline" className="gap-1" data-credits={me?.credits ?? ""}>
                <Coins className="size-3" aria-hidden="true" />
                {me ? `${me.credits ?? 0} credit${me.credits === 1 ? "" : "s"}` : "credits …"}
              </Badge>
              <Button type="button" size="sm" variant="outline" onClick={buyCredits}>
                Buy credits
              </Button>
            </>
          )}
          {auth === "clerk" && <AccountMenu me={me} />}
        </div>
      </header>

      <form onSubmit={onSubmit} className="space-y-6" noValidate>
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={cn(
            "flex flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed p-8 text-center transition-colors",
            dragging ? "border-foreground bg-accent" : "border-border bg-muted/30",
          )}
          data-dropzone
        >
          <FileUp className="size-6 text-muted-foreground" aria-hidden="true" />
          <p className="text-sm">
            Drop a <span className="font-mono">.pdf</span> or <span className="font-mono">.dxf</span>{" "}
            here, or
          </p>
          <Button type="button" variant="outline" size="sm" onClick={() => inputRef.current?.click()}>
            Choose file
          </Button>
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
          <p className="text-xs text-muted-foreground">
            Up to {maxMb} MB. Vector PDFs exported from CAD read best; scanned sets need the vision
            backend.
          </p>
          {file && (
            <p className="mt-1 text-sm" data-selected-file={file.name}>
              <span className="font-medium">{file.name}</span>{" "}
              <span className="text-muted-foreground">({formatBytes(file.size)})</span>
            </p>
          )}
        </div>

        <div className="grid gap-4 sm:grid-cols-[auto_1fr] sm:items-end">
          <div className="space-y-1.5">
            <Label>Locate the site by</Label>
            <ToggleGroup
              type="single"
              variant="outline"
              value={locator}
              onValueChange={(v) => v && setLocator(v as Locator)}
              aria-label="Locate the site by address or APN"
            >
              <ToggleGroupItem value="address" data-locator="address">
                Address
              </ToggleGroupItem>
              <ToggleGroupItem value="apn" data-locator="apn">
                APN
              </ToggleGroupItem>
            </ToggleGroup>
          </div>
          {locator === "address" ? (
            <div className="space-y-1.5">
              <Label htmlFor="plancheck-address">Street address in the City of Los Angeles</Label>
              <Input
                id="plancheck-address"
                name="address"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                placeholder="605 S Irving Blvd, Los Angeles, CA 90005"
                autoComplete="street-address"
                required
              />
            </div>
          ) : (
            <div className="space-y-1.5">
              <Label htmlFor="plancheck-apn">Assessor parcel number</Label>
              <Input
                id="plancheck-apn"
                name="apn"
                value={apn}
                onChange={(e) => setApn(e.target.value)}
                placeholder="5503-016-001"
                inputMode="numeric"
                aria-invalid={apn.trim().length > 0 && apnNormalised === null}
                required
              />
              {apn.trim().length > 0 && apnNormalised === null && (
                <p className="text-xs text-destructive">Use the 4-3-3 form, e.g. 5503-016-001.</p>
              )}
            </div>
          )}
        </div>

        {locator === "address" && (
          <div className="flex flex-wrap gap-2">
            {EXAMPLE_SITES.map((site) => (
              <Button
                key={site.id}
                type="button"
                variant="ghost"
                size="xs"
                onClick={() => setAddress(site.address)}
                title={site.hint}
              >
                {site.name}
              </Button>
            ))}
          </div>
        )}

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="project-type">Project type</Label>
            <Select
              value={projectType}
              onValueChange={(v) => setProjectType(v as ProjectType)}
            >
              <SelectTrigger id="project-type" className="w-full" data-project-type={projectType}>
                <SelectValue placeholder="Let the drawings decide" />
              </SelectTrigger>
              <SelectContent>
                {PROJECT_TYPES.map((t) => (
                  <SelectItem key={t} value={t} data-project-type-option={t}>
                    {PROJECT_TYPE_LABELS[t]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="text-xs text-muted-foreground">
              Selects which facts are relevant (e.g. ADU standards). Optional.
            </p>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="include-summary">Written summary</Label>
            <label
              htmlFor="include-summary"
              className="flex h-9 items-center gap-2 rounded-md border px-3 text-sm"
            >
              <input
                id="include-summary"
                type="checkbox"
                checked={includeSummary}
                onChange={(e) => setIncludeSummary(e.target.checked)}
                className="size-4"
              />
              Include the plain-English summary (explains; never decides)
            </label>
          </div>
        </div>

        {error && <SubmitErrorAlert error={error} billing={billing} onBuy={buyCredits} />}

        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" size="lg" disabled={!canSubmit} data-submit>
            {submitting ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <ArrowRight aria-hidden="true" />
            )}
            {submitting ? "Uploading…" : "Run pre-check"}
          </Button>
          <span className="text-xs text-muted-foreground">
            Nothing is submitted to ePlanLA. ZIMAS is never scraped; zoning comes from public GIS
            layers.
          </span>
        </div>
      </form>

      {jobs && jobs.length > 0 && <RecentJobs jobs={jobs} />}

      <DisclaimerBanner text={PLANCHECK_DISCLAIMER} />
    </div>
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
            <p className="text-muted-foreground">
              Not signed in. The API answered 401 or is unreachable.
            </p>
          )}
          <p className="mt-2 text-muted-foreground">
            Tokens come from <span className="font-mono">window.Clerk.session.getToken()</span>{" "}
            when the Clerk script is loaded, else from{" "}
            <span className="font-mono">localStorage.{DEV_TOKEN_STORAGE_KEY}</span>.
          </p>
        </div>
      )}
    </div>
  );
}

function RecentJobs({ jobs }: { jobs: JobStatus[] }) {
  return (
    <section className="rounded-lg border p-4" data-recent-jobs={jobs.length}>
      <h2 className="text-sm font-semibold">Recent plan checks</h2>
      <ul className="mt-2 divide-y text-sm">
        {jobs.map((j) => (
          <li key={j.job_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <Link
              href={`/plancheck/${encodeURIComponent(j.job_id)}`}
              className="min-w-0 truncate font-medium underline-offset-4 hover:underline"
            >
              {j.input.filename}
            </Link>
            <span className="truncate text-xs text-muted-foreground">
              {j.input.address ?? j.input.apn}
            </span>
            <span className="flex items-center gap-2 text-xs text-muted-foreground">
              <Badge variant={j.status === "failed" ? "destructive" : "secondary"} className="font-mono">
                {j.status === "done" || j.status === "failed"
                  ? j.status
                  : JOB_STEP_LABELS[j.progress.step] ?? j.status}
              </Badge>
              {formatDateTime(j.created_at)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
