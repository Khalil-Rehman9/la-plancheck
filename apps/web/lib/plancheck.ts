/**
 * Types for the Phase 2 plan-check API (`docs/dev/PHASE2_CONTRACTS.md` sections 3, 5 and 6.2).
 *
 * Every interface mirrors the pydantic model in `apps/api/lapc_api/schemas.py`,
 * `packages/rules/lapc_rules/findings.py` and `packages/corrections/lapc_corrections/models.py`
 * field for field. The canonical sample lives in `lib/__fixtures__/plancheck_report.sample.json`
 * and `lib/__tests__/plancheck.test.ts` type-checks it against `PlanCheckReport`.
 */
import type { Citation, FeasibilityReport, ReportSummary, ReviewStatus } from "@/lib/api";

// ---------------------------------------------------------------------------
// Literals (section 3)
// ---------------------------------------------------------------------------

export type ProjectType = "single_family" | "duplex" | "small_multifamily" | "adu";
export type FactMethod = "text_table" | "dimension_string" | "vision" | "computed" | "manual";
export type FactStatus = "ok" | "needs_info";
export type FindingStatus = "pass" | "fail" | "needs_info" | "not_applicable";
export type CoordSpace = "pdf_points" | "raster_px";
export type Severity = "info" | "caution" | "blocker";
export type RuleCategory =
  | "lot"
  | "density"
  | "height"
  | "setback"
  | "floor_area"
  | "lot_coverage"
  | "open_space"
  | "parking"
  | "adu"
  | "sb9"
  | "informational";
export type SheetKind =
  | "site_plan"
  | "floor_plan"
  | "elevation"
  | "section"
  | "title"
  | "area_table"
  | "other";

export const PROJECT_TYPES: readonly ProjectType[] = [
  "single_family",
  "duplex",
  "small_multifamily",
  "adu",
];

export const PROJECT_TYPE_LABELS: Record<ProjectType, string> = {
  single_family: "Single-family dwelling",
  duplex: "Duplex",
  small_multifamily: "Small multi-family (3-4 units)",
  adu: "Accessory dwelling unit",
};

export const FINDING_STATUSES: readonly FindingStatus[] = [
  "fail",
  "needs_info",
  "pass",
  "not_applicable",
];

export const SHEET_KIND_LABELS: Record<SheetKind, string> = {
  site_plan: "Site plan",
  floor_plan: "Floor plan",
  elevation: "Elevation",
  section: "Section",
  title: "Title / cover",
  area_table: "Area table",
  other: "Other",
};

/** The API's disclaimer (`PLANCHECK_DISCLAIMER`), used before a report exists. */
export const PLANCHECK_DISCLAIMER =
  "Pre-check, not approval. Facts were extracted from the uploaded drawings by software and may " +
  "be wrong or incomplete; zoning and hazard data come from public GIS layers and may be out of " +
  "date. Final determinations are made by LADBS and Los Angeles City Planning. Nothing here is a " +
  "permit, a clearance or a compliance finding.";

// ---------------------------------------------------------------------------
// Fact vocabulary (section 3, pinned labels and units)
// ---------------------------------------------------------------------------

export interface FactSpec {
  label: string;
  unit: string | null;
  kind: "site" | "proposal";
}

/** `lapc_rules.findings.FACT_SPECS`, the one shared label/unit table. */
export const FACT_SPECS: Record<string, FactSpec> = {
  lot_area_sqft: { label: "Lot area", unit: "sq ft", kind: "site" },
  lot_width_ft: { label: "Lot width", unit: "ft", kind: "site" },
  lot_depth_ft: { label: "Lot depth", unit: "ft", kind: "site" },
  average_slope_pct: { label: "Average slope", unit: "%", kind: "site" },
  height_district: { label: "Height district", unit: null, kind: "site" },
  near_major_transit: { label: "Near major transit", unit: null, kind: "site" },
  buildable_area_sqft: { label: "Buildable area", unit: "sq ft", kind: "site" },
  building_footprint_sqft: { label: "Building footprint", unit: "sq ft", kind: "proposal" },
  lot_coverage_pct: { label: "Lot coverage", unit: "%", kind: "proposal" },
  proposed_rfa_sqft: { label: "Residential floor area (total)", unit: "sq ft", kind: "proposal" },
  floor_area_by_level: { label: "Floor area by level", unit: "sq ft", kind: "proposal" },
  proposed_height_ft: { label: "Building height", unit: "ft", kind: "proposal" },
  height_datum: { label: "Height measured from", unit: null, kind: "proposal" },
  roof_slope_pct: { label: "Roof slope", unit: "%", kind: "proposal" },
  stories: { label: "Stories", unit: "stories", kind: "proposal" },
  front_setback_ft: { label: "Front setback", unit: "ft", kind: "proposal" },
  side_setback_ft: { label: "Side setback (smallest)", unit: "ft", kind: "proposal" },
  rear_setback_ft: { label: "Rear setback", unit: "ft", kind: "proposal" },
  parking_spaces: { label: "Parking spaces (total)", unit: "spaces", kind: "proposal" },
  parking_covered: { label: "Covered parking spaces", unit: "spaces", kind: "proposal" },
  parking_uncovered: { label: "Uncovered parking spaces", unit: "spaces", kind: "proposal" },
  open_space_sqft: { label: "Usable open space", unit: "sq ft", kind: "proposal" },
  proposed_units: { label: "Dwelling units", unit: "units", kind: "proposal" },
  units_by_habitable_rooms: { label: "Units by habitable rooms", unit: "units", kind: "proposal" },
  adu_present: { label: "ADU on the plans", unit: null, kind: "proposal" },
  adu_type: { label: "ADU type", unit: null, kind: "proposal" },
  adu_floor_area_sqft: { label: "ADU floor area", unit: "sq ft", kind: "proposal" },
  adu_height_ft: { label: "ADU height", unit: "ft", kind: "proposal" },
  adu_side_setback_ft: { label: "ADU side setback", unit: "ft", kind: "proposal" },
  adu_rear_setback_ft: { label: "ADU rear setback", unit: "ft", kind: "proposal" },
};

export const FACT_KEYS: readonly string[] = Object.keys(FACT_SPECS);

/** Human label for a fact key; unknown keys are shown as the key itself. */
export function factLabel(key: string): string {
  return FACT_SPECS[key]?.label ?? key;
}

// ---------------------------------------------------------------------------
// Rules models (section 3)
// ---------------------------------------------------------------------------

export interface SheetRef {
  sheet_number: string | null;
  sheet_title: string | null;
  /** 0-based page in the uploaded file. */
  page_index: number;
  /** [x0, y0, x1, y1] in `coord_space`, origin top-left. */
  bbox: number[] | null;
  coord_space: CoordSpace;
  raw_text: string | null;
}

export type FactValue = number | string | boolean | Record<string, number> | null;

export interface ProposalFact {
  key: string;
  label: string;
  /** `null` when `status === "needs_info"`. */
  value: FactValue;
  unit: string | null;
  confidence: number;
  status: FactStatus;
  method: FactMethod;
  sources: SheetRef[];
  note: string | null;
}

/**
 * Compact fact as `feasibility.proposal.facts` carries it in the sample fixture (value, unit,
 * confidence, status only). The contract (section 3) types `Proposal.facts` as full
 * `ProposalFact`s; the API's `FeasibilityReport.proposal` may use either form, so both are
 * accepted. The web renders the top-level `facts[]`, never this map.
 */
export interface ProposalFactSummary {
  value: FactValue;
  unit: string | null;
  confidence: number;
  status: FactStatus;
  note?: string | null;
}

export interface Proposal {
  project_type: ProjectType | null;
  source: "manual" | "extraction";
  /** Keyed by fact key. */
  facts: Record<string, ProposalFact | ProposalFactSummary>;
}

export interface Finding {
  finding_id: string;
  rule_id: string;
  title: string;
  category: RuleCategory;
  check: string;
  status: FindingStatus;
  measured: number | string | null;
  limit: number | string | null;
  unit: string | null;
  message: string;
  explanation: string;
  citation: Citation;
  sheet_refs: SheetRef[];
  fact_keys: string[];
  review_status: ReviewStatus;
  severity: Severity;
}

// ---------------------------------------------------------------------------
// Corrections (section 5)
// ---------------------------------------------------------------------------

export type CorrectionTopic =
  | "setbacks"
  | "height"
  | "floor_area"
  | "lot_coverage"
  | "parking"
  | "open_space"
  | "density"
  | "hillside"
  | "hpoz"
  | "coastal"
  | "specific_plan"
  | "adu"
  | "sb9"
  | "general";

export type CorrectionFrequency = "very_common" | "common" | "occasional";

export interface Correction {
  correction_id: string;
  topic: CorrectionTopic;
  text: string;
  citation: Citation;
  project_types: ProjectType[];
  triggered_by: string[];
  frequency: CorrectionFrequency;
  source: "curated" | "model";
  review_status: ReviewStatus;
  notes: string | null;
}

// ---------------------------------------------------------------------------
// Plan-check report (section 6.2)
// ---------------------------------------------------------------------------

export interface SheetInfo {
  page_index: number;
  sheet_number: string | null;
  title: string | null;
  kind: SheetKind;
  width: number;
  height: number;
  coord_space: CoordSpace;
  /** Root-relative API paths (`/plancheck/jobs/{id}/sheets/{n}.png?w=240`); wrap in `absoluteApiUrl`. */
  thumbnail_url: string;
  raster_url: string;
  classification_confidence: number;
  classification_method: "heuristic" | "vision";
}

export type MarkupKind = "bbox" | "polyline";
export type MarkupStatus = FindingStatus | "fact";

export interface Markup {
  id: string;
  page_index: number;
  kind: MarkupKind;
  /** bbox: `[x0, y0, x1, y1]`; polyline: `[[x, y], ...]` (closed: first === last). */
  coords: number[] | number[][];
  coord_space: CoordSpace;
  /** `#rrggbb` */
  color: string;
  label: string;
  finding_id: string | null;
  fact_key: string | null;
  status: MarkupStatus;
}

export interface ReportStats {
  findings: Record<FindingStatus, number>;
  facts: Record<FactStatus, number>;
  sheets_by_kind: Record<string, number>;
}

export interface ExtractionInfo {
  backend: string;
  vision_model: string | null;
  confidence_thresholds: Record<string, number>;
  pipeline_version: string;
  warnings: string[];
}

export interface UsageInfo {
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  model: string | null;
}

export interface SourceInfo {
  format: "pdf" | "dxf";
  page_count: number;
  file_url: string;
  sha256: string;
}

export interface PlanCheckInput {
  filename: string;
  content_type: string;
  size_bytes: number;
  address: string | null;
  apn: string | null;
  project_type: ProjectType | null;
}

export interface ReportLinks {
  json: string;
  pdf: string;
  file: string;
}

export interface PlanCheckReport {
  job_id: string;
  schema_version: string;
  kind: "pre_check";
  disclaimer: string;
  generated_at: string;
  input: PlanCheckInput;
  source: SourceInfo;
  /** Phase 1 report (schema 1.1) built with the extracted proposal. */
  feasibility: FeasibilityReport;
  sheets: SheetInfo[];
  facts: ProposalFact[];
  findings: Finding[];
  markups: Markup[];
  commonly_cited: Correction[];
  summary: ReportSummary | null;
  stats: ReportStats;
  extraction: ExtractionInfo;
  usage: UsageInfo;
  links: ReportLinks;
  warnings: string[];
}

// ---------------------------------------------------------------------------
// Jobs (section 6.2)
// ---------------------------------------------------------------------------

export type JobState = "queued" | "running" | "done" | "failed";

export type JobStep =
  | "queued"
  | "ingest"
  | "classify"
  | "extract"
  | "feasibility"
  | "checks"
  | "markups"
  | "summary"
  | "render"
  | "done"
  | "failed";

export const JOB_STEP_LABELS: Record<JobStep, string> = {
  queued: "Waiting for a worker",
  ingest: "Reading the drawing set",
  classify: "Classifying sheets",
  extract: "Extracting facts",
  feasibility: "Locating the parcel and zoning",
  checks: "Running the zoning checks",
  markups: "Placing sheet markups",
  summary: "Writing the summary",
  render: "Rendering the report",
  done: "Done",
  failed: "Failed",
};

export interface JobProgress {
  step: JobStep;
  /** 0-100 */
  pct: number;
  message: string;
}

export type JobErrorCode =
  | "parcel_not_found"
  | "geocode_failed"
  | "outside_city_of_la"
  | "outside_fixture_coverage"
  | "extraction_failed"
  | "internal_error";

export interface JobError {
  code: JobErrorCode | string;
  message: string;
}

export interface JobLinks {
  self: string;
  json: string;
  pdf: string;
  file: string;
}

export interface JobStatus {
  job_id: string;
  status: JobState;
  created_at: string;
  updated_at: string;
  progress: JobProgress;
  input: PlanCheckInput;
  error: JobError | null;
  /** Present only when `status === "done"`. */
  report: PlanCheckReport | null;
  links: JobLinks;
}

/** Response of `POST /plancheck/jobs` (202). */
export interface JobCreated {
  job_id: string;
  status: JobState;
  links: { self: string };
}

/** Response of `GET /plancheck/jobs`. */
export interface JobList {
  jobs: JobStatus[];
}

// ---------------------------------------------------------------------------
// Account and billing (section 6.7)
// ---------------------------------------------------------------------------

export interface MeResponse {
  user_id: string;
  email: string | null;
  auth_mode: string;
  billing_mode: string;
  /** `null` when billing is off. */
  credits: number | null;
}

export interface CheckoutResponse {
  checkout_url: string;
  session_id: string;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/**
 * Recompute `ReportStats` from the report body. Every finding and fact status is present (zero
 * when absent); `sheets_by_kind` lists only the kinds that occur, in first-seen order. Equals
 * `report.stats` for a well-formed report (asserted on the sample fixture).
 */
export function summariseStats(
  report: Pick<PlanCheckReport, "findings" | "facts" | "sheets">,
): ReportStats {
  const findings: Record<FindingStatus, number> = {
    pass: 0,
    fail: 0,
    needs_info: 0,
    not_applicable: 0,
  };
  for (const f of report.findings) findings[f.status] += 1;
  const facts: Record<FactStatus, number> = { ok: 0, needs_info: 0 };
  for (const f of report.facts) facts[f.status] += 1;
  const sheets_by_kind: Record<string, number> = {};
  for (const s of report.sheets) sheets_by_kind[s.kind] = (sheets_by_kind[s.kind] ?? 0) + 1;
  return { findings, facts, sheets_by_kind };
}

/** Human label for a finding status. */
export function findingStatusLabel(status: FindingStatus | MarkupStatus): string {
  switch (status) {
    case "pass":
      return "Pass";
    case "fail":
      return "Fail";
    case "needs_info":
      return "Needs info";
    case "not_applicable":
      return "Not applicable";
    case "fact":
      return "Fact";
  }
}

/** Format a fact value for display: numbers with separators, booleans as yes/no, dicts as pairs. */
export function formatFactValue(value: FactValue, unit: string | null = null): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "number") {
    const text = value.toLocaleString("en-US", { maximumFractionDigits: 2 });
    return unit ? `${text} ${unit}` : text;
  }
  if (typeof value === "string") return value;
  const parts = Object.entries(value).map(
    ([k, v]) => `${k}: ${v.toLocaleString("en-US", { maximumFractionDigits: 2 })}`,
  );
  const text = parts.join(" · ");
  return unit ? `${text} ${unit}` : text;
}

/** Human-readable file size, e.g. "1.2 MB". */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
