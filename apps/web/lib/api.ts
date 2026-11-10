/**
 * Typed client for the LA PlanCheck API.
 *
 * The types below mirror `docs/dev/PHASE1_CONTRACTS.md` section 3 (`POST /feasibility`) and the
 * Phase 2 additions of `docs/dev/PHASE2_CONTRACTS.md` sections 6.1-6.2 and 7 exactly. Keep them
 * in sync with `apps/api/lapc_api/schemas.py`; the plan-check shapes live in `lib/plancheck.ts`.
 */
import { authHeaders } from "@/lib/auth";
import type {
  CheckoutResponse,
  Finding,
  JobCreated,
  JobList,
  JobStatus,
  MeResponse,
  ProjectType,
  Proposal,
} from "@/lib/plancheck";

// ---------------------------------------------------------------------------
// Shared pieces
// ---------------------------------------------------------------------------

/** A code citation. `url` may point at the LAMC chapter root when the exact anchor is unknown. */
export interface Citation {
  code: string;
  section: string;
  title: string | null;
  url: string | null;
}

export type ReviewStatus = "verified" | "needs_verification";

export interface EnvelopeItem {
  /** Stable key, e.g. `max_height_ft`, `front_setback_ft`, `adu_max_sqft`. */
  key: string;
  label: string;
  value: number | string | null;
  unit: string | null;
  /** Human text, e.g. "33 ft (28 ft where roof slope < 25%)". */
  value_text: string;
  rule_id: string;
  citation: Citation;
  conditions: string | null;
  notes: string | null;
  review_status: ReviewStatus;
}

export type GeoJsonPolygon = { type: "Polygon"; coordinates: number[][][] };
export type GeoJsonMultiPolygon = { type: "MultiPolygon"; coordinates: number[][][][] };
export type GeoJsonGeometry = GeoJsonPolygon | GeoJsonMultiPolygon;

// ---------------------------------------------------------------------------
// Report sections
// ---------------------------------------------------------------------------

export interface ReportInput {
  address: string | null;
  apn: string | null;
}

export type GeocoderName = "census" | "nominatim" | "fixture" | "apn";

export interface ReportLocation {
  matched_address: string | null;
  lon: number;
  lat: number;
  geocoder: GeocoderName;
}

export type LotAreaSource = "assessor" | "geometry";

export interface ReportParcel {
  apn: string;
  ain: string | null;
  situs_address: string | null;
  use_type: string | null;
  use_description: string | null;
  lot_area_sqft: number;
  lot_area_source: LotAreaSource;
  lot_width_ft: number | null;
  lot_depth_ft: number | null;
  /** Width/depth are approximations from the minimum rotated rectangle, never measured frontage. */
  dimensions_source: "min_rotated_rectangle" | null;
  geometry: GeoJsonGeometry;
  /** [lon, lat] */
  centroid: [number, number];
}

export interface ZoneShare {
  zone_string: string;
  area_fraction: number;
}

export interface ReportZoning {
  zone_string: string;
  zone_class: string;
  zone_family: string;
  height_district: string | null;
  qualifiers: string[];
  overlays: string[];
  split_zoning: boolean;
  zones: ZoneShare[];
  zone_description: string | null;
  is_residential: boolean;
}

export type FlagStatus = "yes" | "no" | "unknown";
export type FlagSeverity = "info" | "caution" | "blocker";

export interface ReportFlag {
  key: string;
  label: string;
  status: FlagStatus;
  severity: FlagSeverity;
  explanation: string;
  impact: string;
  source_dataset: string | null;
  attributes: Record<string, unknown>;
  citation: Citation | null;
}

export interface ReportEnvelope {
  zone_class: string;
  rules_pack: string;
  rules_version: string;
  effective_date: string;
  items: EnvelopeItem[];
}

export type Sb9Eligibility = "likely" | "conditional" | "unlikely" | "not_applicable";

export interface ReportSb9 {
  eligibility: Sb9Eligibility;
  reasons: string[];
  citation: Citation | null;
  /** The rule pack's site-independent description of what SB 9 allows. */
  summary: string | null;
}

export interface ReportAdu {
  allowed: boolean;
  items: EnvelopeItem[];
  notes: string[];
  citation: Citation | null;
}

export type SummaryBackend = "claude_agent_sdk" | "template";

export interface ReportSummary {
  /** Markdown. */
  text: string;
  generated_by: SummaryBackend;
  model: string | null;
  citations: string[];
  tool_calls: string[];
}

export type DataMode = "postgis" | "fixtures";

export interface ReportData {
  mode: DataMode;
  /** dataset key -> ISO date (or null when unknown). */
  vintage: Record<string, string | null>;
}

/** Response body of `POST /feasibility`. All keys are always present; nulls allowed. */
export interface FeasibilityReport {
  report_id: string;
  generated_at: string;
  schema_version: string;
  kind: "pre_check";
  disclaimer: string;
  input: ReportInput;
  location: ReportLocation;
  parcel: ReportParcel;
  zoning: ReportZoning;
  flags: ReportFlag[];
  envelope: ReportEnvelope;
  sb9: ReportSb9;
  adu: ReportAdu;
  /** `null` when the request set `include_summary: false`. */
  summary: ReportSummary | null;
  data: ReportData;
  warnings: string[];
  /** Schema 1.1: the proposal the findings were checked against; `null` without one. */
  proposal: Proposal | null;
  /** Schema 1.1: `run_checks` output; `[]` without a proposal. */
  findings: Finding[];
}

/**
 * `proposal` of `POST /feasibility` (schema 1.1). A fact value is a plain value or a
 * `{value, unit, confidence, status, note}` spec; the API converts it with `Proposal.from_simple`.
 */
export interface ProposalInput {
  project_type?: ProjectType | null;
  facts: Record<string, unknown>;
}

/** Request body of `POST /feasibility`. Exactly one of `address` / `apn` should be set. */
export interface FeasibilityRequest {
  address?: string;
  apn?: string;
  include_summary?: boolean;
  proposal?: ProposalInput | null;
}

// ---------------------------------------------------------------------------
// Other endpoints
// ---------------------------------------------------------------------------

export interface HealthResponse {
  status: string;
  data_mode: DataMode;
  rules_version: string;
  summary_backend: SummaryBackend;
}

/** One entry of the dataset catalogue (`GET /datasets`, see `lapc_geo/datasets.yaml`). */
export interface DatasetEntry {
  key: string;
  title: string;
  publisher: string | null;
  portal_url: string | null;
  service_url: string | null;
  service_url_verified: boolean;
  search_terms: string[];
  geometry: string | null;
  fields: Record<string, string>;
  role: "zoning" | "parcels" | "overlay" | "hazard" | "boundary" | string;
  flag_key: string | null;
  license: string | null;
  redistribution: "ok" | "attribution" | "runtime_only" | string | null;
  refresh: string | null;
  notes: string | null;
  /** Extra catalogue fields emitted by `lapc_geo` beyond the contract shape. */
  alternate_service_urls?: string[];
  optional?: boolean;
  derived_from?: string | null;
  where?: string | null;
}

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------

export type ApiErrorCode =
  | "parcel_not_found"
  | "geocode_failed"
  | "outside_city_of_la"
  | "outside_fixture_coverage"
  | "unsupported_file_type"
  | "upload_too_large"
  | "payment_required"
  | "unauthorized"
  | "job_forbidden"
  | "job_not_found"
  | "job_not_done"
  | "sheet_not_found"
  | "billing_disabled"
  | "invalid_signature"
  | "validation_error"
  | "network_error"
  | "bad_response"
  | "http_error";

/** Short titles for every contract error code (used by the error cards). */
export const API_ERROR_TITLES: Record<ApiErrorCode, string> = {
  parcel_not_found: "No parcel found",
  geocode_failed: "Address not found",
  outside_city_of_la: "Outside the City of Los Angeles",
  outside_fixture_coverage: "Not covered by the offline sample data",
  unsupported_file_type: "Unsupported file type",
  upload_too_large: "File too large",
  payment_required: "No credits left",
  unauthorized: "Sign-in required",
  job_forbidden: "Not your job",
  job_not_found: "Job not found",
  job_not_done: "Report not ready",
  sheet_not_found: "Sheet not found",
  billing_disabled: "Billing is off",
  invalid_signature: "Invalid signature",
  validation_error: "Invalid request",
  network_error: "API unreachable",
  bad_response: "Unexpected response",
  http_error: "Request failed",
};

/** Title for an error code; unknown codes get a generic title. */
export function apiErrorTitle(code: string): string {
  return (API_ERROR_TITLES as Record<string, string>)[code] ?? "Request failed";
}

/** Contract error code implied by an HTTP status when the body carries none (e.g. a proxy's 413 page). */
export function codeForStatus(status: number): ApiErrorCode {
  switch (status) {
    case 401:
      return "unauthorized";
    case 402:
      return "payment_required";
    case 413:
      return "upload_too_large";
    case 422:
      return "validation_error";
    default:
      return "http_error";
  }
}

/** Error raised by the API client. `code` is the API's error code when the API supplied one. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: ApiErrorCode | string;

  constructor(message: string, options: { status: number; code: ApiErrorCode | string }) {
    super(message);
    this.name = "ApiError";
    this.status = options.status;
    this.code = options.code;
  }
}

interface FastApiValidationItem {
  loc?: Array<string | number>;
  msg?: string;
}

/**
 * Turn an error response body into an `ApiError`.
 *
 * Handles the contract's `{detail: {code, message}}` shape (404), FastAPI's
 * `{detail: [{loc, msg}]}` validation shape (422) and arbitrary bodies.
 */
export function parseApiError(status: number, body: unknown): ApiError {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (detail && typeof detail === "object" && !Array.isArray(detail)) {
      const d = detail as { code?: unknown; message?: unknown };
      const code = typeof d.code === "string" ? d.code : codeForStatus(status);
      const message =
        typeof d.message === "string" ? d.message : `Request failed with status ${status}`;
      return new ApiError(message, { status, code });
    }
    if (Array.isArray(detail)) {
      const message = (detail as FastApiValidationItem[])
        .map((item) => {
          const loc = (item.loc ?? []).filter((p) => p !== "body").join(".");
          return loc ? `${loc}: ${item.msg ?? "invalid"}` : (item.msg ?? "invalid");
        })
        .join("; ");
      return new ApiError(message || "Invalid request", { status, code: "validation_error" });
    }
    if (typeof detail === "string") {
      return new ApiError(detail, { status, code: codeForStatus(status) });
    }
  }
  return new ApiError(`Request failed with status ${status}`, {
    status,
    code: codeForStatus(status),
  });
}

// ---------------------------------------------------------------------------
// Client
// ---------------------------------------------------------------------------

export const DEFAULT_API_BASE = "http://localhost:8000";

/**
 * Base URL of the API (`NEXT_PUBLIC_API_URL`, default `http://localhost:8000`), without a
 * trailing slash. A relative value such as `/api` goes through the Next.js rewrite.
 */
export function apiBase(): string {
  const raw = process.env.NEXT_PUBLIC_API_URL?.trim();
  const base = raw && raw.length > 0 ? raw : DEFAULT_API_BASE;
  return base.replace(/\/+$/, "");
}

async function readJson(res: Response): Promise<unknown> {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
}

/**
 * Make `pathOrUrl` absolute against `apiBase()`.
 *
 * The API returns root-relative paths (`links.*`, `thumbnail_url`, `raster_url`,
 * `source.file_url`) unless `LAPC_PUBLIC_API_URL` is set; absolute URLs (any scheme) pass
 * through unchanged. Idempotent for a relative base such as `/api`: a path that already starts
 * with the base is returned as is.
 */
export function absoluteApiUrl(pathOrUrl: string): string {
  const value = pathOrUrl.trim();
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(value) || value.startsWith("//")) return value;
  const base = apiBase();
  const path = value.startsWith("/") ? value : `/${value}`;
  if (!/^https?:\/\//i.test(base) && (path === base || path.startsWith(`${base}/`))) return path;
  return `${base}${path}`;
}

/** Root-relative `GET /plancheck/jobs/{id}/sheets/{n}.png[?w=]` path (wrap in `absoluteApiUrl`). */
export function jobSheetPngUrl(jobId: string, pageIndex: number, width?: number): string {
  const base = `/plancheck/jobs/${encodeURIComponent(jobId)}/sheets/${pageIndex}.png`;
  return width && width > 0 ? `${base}?w=${Math.round(width)}` : base;
}

/** Root-relative `GET /plancheck/jobs/{id}/file` path. */
export function jobFileUrl(jobId: string): string {
  return `/plancheck/jobs/${encodeURIComponent(jobId)}/file`;
}

/** Root-relative `GET /plancheck/jobs/{id}/report.pdf` path. */
export function jobReportPdfUrl(jobId: string): string {
  return `/plancheck/jobs/${encodeURIComponent(jobId)}/report.pdf`;
}

/** Root-relative `GET /plancheck/jobs/{id}/report.json` path. */
export function jobReportJsonUrl(jobId: string): string {
  return `/plancheck/jobs/${encodeURIComponent(jobId)}/report.json`;
}

/** Root-relative `GET /feasibility/report.pdf?address=|apn=[&include_summary=]` path. */
export function feasibilityPdfUrl(
  params: Pick<FeasibilityRequest, "address" | "apn" | "include_summary">,
): string {
  const q = new URLSearchParams();
  if (params.apn) q.set("apn", params.apn);
  else if (params.address) q.set("address", params.address);
  if (params.include_summary !== undefined) q.set("include_summary", String(params.include_summary));
  const query = q.toString();
  return query ? `/feasibility/report.pdf?${query}` : "/feasibility/report.pdf";
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = absoluteApiUrl(path);
  let res: Response;
  try {
    const auth = await authHeaders();
    const headers = { ...auth, ...(init?.headers as Record<string, string> | undefined) };
    res = await fetch(url, { cache: "no-store", ...init, headers });
  } catch (err) {
    const reason = err instanceof Error ? err.message : String(err);
    throw new ApiError(`Could not reach the API at ${apiBase()} (${reason}).`, {
      status: 0,
      code: "network_error",
    });
  }
  const body = await readJson(res);
  if (!res.ok) {
    throw parseApiError(res.status, body);
  }
  if (body === null || typeof body !== "object") {
    throw new ApiError("The API returned an unexpected response.", {
      status: res.status,
      code: "bad_response",
    });
  }
  return body as T;
}

/** `POST /feasibility` for an address or APN. Throws `ApiError`. */
export async function fetchFeasibility(
  input: FeasibilityRequest,
  init?: Pick<RequestInit, "signal">,
): Promise<FeasibilityReport> {
  return request<FeasibilityReport>("/feasibility", {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify(input),
    signal: init?.signal,
  });
}

/** `GET /datasets`: the dataset catalogue. */
export async function fetchDatasets(init?: Pick<RequestInit, "signal">): Promise<DatasetEntry[]> {
  const body = await request<DatasetEntry[] | { datasets: DatasetEntry[] }>("/datasets", {
    headers: { accept: "application/json" },
    signal: init?.signal,
  });
  return Array.isArray(body) ? body : body.datasets;
}

/** `GET /health`. */
export async function fetchHealth(init?: Pick<RequestInit, "signal">): Promise<HealthResponse> {
  return request<HealthResponse>("/health", {
    headers: { accept: "application/json" },
    signal: init?.signal,
  });
}

// ---------------------------------------------------------------------------
// Plan-check jobs, account and billing (Phase 2)
// ---------------------------------------------------------------------------

/**
 * `POST /plancheck/jobs` (multipart). `formData` carries `file`, `address` or `apn`, optional
 * `project_type` and `include_summary`. The browser sets the multipart boundary itself, so no
 * content-type header is added. Throws `ApiError` (400 unsupported_file_type, 413
 * upload_too_large, 401 unauthorized, 402 payment_required, 422 validation_error).
 */
export async function createPlanCheckJob(
  formData: FormData,
  init?: Pick<RequestInit, "signal">,
): Promise<JobCreated> {
  return request<JobCreated>("/plancheck/jobs", {
    method: "POST",
    headers: { accept: "application/json" },
    body: formData,
    signal: init?.signal,
  });
}

/** `GET /plancheck/jobs/{id}`: status, progress and (when done) the report. */
export async function fetchJob(jobId: string, init?: Pick<RequestInit, "signal">): Promise<JobStatus> {
  return request<JobStatus>(`/plancheck/jobs/${encodeURIComponent(jobId)}`, {
    headers: { accept: "application/json" },
    signal: init?.signal,
  });
}

/** `GET /plancheck/jobs?limit=`: the current user's jobs, newest first. */
export async function fetchJobs(
  limit = 20,
  init?: Pick<RequestInit, "signal">,
): Promise<JobStatus[]> {
  const body = await request<JobList>(`/plancheck/jobs?limit=${limit}`, {
    headers: { accept: "application/json" },
    signal: init?.signal,
  });
  return body.jobs ?? [];
}

/** `GET /me`: user id, auth/billing modes and the credit balance. */
export async function fetchMe(init?: Pick<RequestInit, "signal">): Promise<MeResponse> {
  return request<MeResponse>("/me", { headers: { accept: "application/json" }, signal: init?.signal });
}

/** `POST /billing/checkout`: a Stripe Checkout session (404 billing_disabled when billing is off). */
export async function createCheckout(init?: Pick<RequestInit, "signal">): Promise<CheckoutResponse> {
  return request<CheckoutResponse>("/billing/checkout", {
    method: "POST",
    headers: { accept: "application/json" },
    signal: init?.signal,
  });
}
