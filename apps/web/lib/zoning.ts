/**
 * Pure display helpers for the report UI (no React, no network).
 *
 * The API already decides everything (zone parsing, flags, envelope). These helpers only
 * format what the API returned for display and are covered by `pnpm test`.
 */
import type {
  Citation,
  EnvelopeItem,
  FeasibilityReport,
  FlagSeverity,
  FlagStatus,
  ReportFlag,
  ReportZoning,
  Sb9Eligibility,
} from "@/lib/api";

// ---------------------------------------------------------------------------
// Zone strings
// ---------------------------------------------------------------------------

export type ZoneChipKind = "class" | "height" | "qualifier" | "overlay";

export interface ZoneChip {
  kind: ZoneChipKind;
  /** Short text shown in the chip, e.g. "R1", "HD 1VL", "[Q]", "HCR". */
  text: string;
  /** Longer description for a tooltip / title attribute. */
  title: string;
}

export interface ParsedZoneString {
  zoneClass: string;
  heightDistrict: string | null;
  qualifiers: string[];
  overlays: string[];
}

const QUALIFIER_TITLES: Record<string, string> = {
  Q: "[Q] Qualified classification: site-specific conditions attached to the zone (LAMC 12.32 G.2)",
  T: "(T) Tentative classification: street dedication / improvement conditions (LAMC 12.32 G.1)",
  D: "[D] Development limitation on height, FAR or density (LAMC 12.32 G.3)",
};

const HEIGHT_DISTRICT_TITLES: Record<string, string> = {
  "1": "Height District 1 (LAMC 12.21.1)",
  "1L": "Height District 1L (limited height; LAMC 12.21.1)",
  "1VL": "Height District 1VL (very limited height; LAMC 12.21.1)",
  "1XL": "Height District 1XL (extra limited height; LAMC 12.21.1)",
  "2": "Height District 2 (LAMC 12.21.1)",
  "3": "Height District 3 (LAMC 12.21.1)",
  "4": "Height District 4 (LAMC 12.21.1)",
};

const OVERLAY_TITLES: Record<string, string> = {
  HCR: "Hillside Construction Regulation district (LAMC 13.20)",
  O: "Oil Drilling district (LAMC 13.01)",
  S: "Animal Slaughtering district (LAMC 13.02)",
  G: "Surface Mining district (LAMC 13.03)",
  K: "Equinekeeping district (LAMC 13.05)",
  CA: "Commercial and Artcraft district (LAMC 13.06)",
  POD: "Pedestrian Oriented district (LAMC 13.07)",
  CDO: "Community Design Overlay district (LAMC 13.08)",
  MU: "Mixed Use district (LAMC 13.09)",
  FH: "Fence Height district (LAMC 13.10)",
  SN: "Sign district (LAMC 13.11)",
  RFA: "Residential Floor Area district (LAMC 13.12)",
  RPD: "Residential Planned Development district (LAMC 13.04)",
  NSO: "Neighborhood Stabilization Overlay district (LAMC 13.13)",
  RIO: "River Improvement Overlay district (LAMC 13.17)",
  CPIO: "Community Plan Implementation Overlay district (LAMC 13.14)",
  HPOZ: "Historic Preservation Overlay Zone (LAMC 12.20.3)",
  SP: "Specific Plan area (LAMC 11.5.7)",
};

const HEIGHT_DISTRICT_RE = /^(1(?:L|VL|XL)?|[234])(D)?$/i;

/**
 * Split a ZIMAS-style zone string such as `[Q]R3-1-CDO` or `(T)(Q)R4-2` into its parts.
 *
 * This is a display-side convenience (used for the split-zoning list, where only the
 * raw string is available); the authoritative parse comes from the API.
 */
export function parseZoneString(raw: string): ParsedZoneString {
  let rest = raw.trim();
  const qualifiers: string[] = [];
  const prefix = /^[[(]([A-Za-z]+)[\])]/;
  for (let m = prefix.exec(rest); m; m = prefix.exec(rest)) {
    const q = m[1].toUpperCase();
    if (!qualifiers.includes(q)) qualifiers.push(q);
    rest = rest.slice(m[0].length).trimStart();
  }

  const tokens = rest.split("-").map((t) => t.trim()).filter(Boolean);
  const zoneClass = tokens.shift() ?? "";
  let heightDistrict: string | null = null;
  const overlays: string[] = [];

  if (tokens.length > 0) {
    const hd = HEIGHT_DISTRICT_RE.exec(tokens[0]);
    if (hd) {
      heightDistrict = hd[1].toUpperCase();
      if (hd[2] && !qualifiers.includes("D")) qualifiers.push("D");
      tokens.shift();
    }
  }
  for (const t of tokens) {
    const o = t.toUpperCase();
    if (!overlays.includes(o)) overlays.push(o);
  }
  return { zoneClass, heightDistrict, qualifiers, overlays };
}

/** Human title for a height district code such as `1VL`. */
export function describeHeightDistrict(code: string): string {
  return HEIGHT_DISTRICT_TITLES[code.toUpperCase()] ?? `Height District ${code}`;
}

/** Human title for a zone qualifier such as `Q`. */
export function describeQualifier(code: string): string {
  return QUALIFIER_TITLES[code.toUpperCase()] ?? `${code} qualifier`;
}

/** Human title for an overlay / supplemental use district suffix such as `HCR`. */
export function describeOverlay(code: string): string {
  return OVERLAY_TITLES[code.toUpperCase()] ?? `${code} supplemental use district / overlay`;
}

function qualifierText(q: string): string {
  const code = q.toUpperCase();
  return code === "T" ? "(T)" : `[${code}]`;
}

/**
 * Turn a zone string or the API's zoning section into display chips, in the order
 * qualifiers, zone class, height district, overlays.
 */
export function formatZone(input: string | ReportZoning): ZoneChip[] {
  const parsed: ParsedZoneString =
    typeof input === "string"
      ? parseZoneString(input)
      : {
          zoneClass: input.zone_class,
          heightDistrict: input.height_district,
          qualifiers: input.qualifiers,
          overlays: input.overlays,
        };
  const classTitle =
    typeof input === "string" || !input.zone_description
      ? `Zone class ${parsed.zoneClass}`
      : input.zone_description;

  const chips: ZoneChip[] = parsed.qualifiers.map((q) => ({
    kind: "qualifier" as const,
    text: qualifierText(q),
    title: describeQualifier(q),
  }));
  if (parsed.zoneClass) {
    chips.push({ kind: "class", text: parsed.zoneClass, title: classTitle });
  }
  if (parsed.heightDistrict) {
    chips.push({
      kind: "height",
      text: `HD ${parsed.heightDistrict}`,
      title: describeHeightDistrict(parsed.heightDistrict),
    });
  }
  for (const o of parsed.overlays) {
    chips.push({ kind: "overlay", text: o, title: describeOverlay(o) });
  }
  return chips;
}

// ---------------------------------------------------------------------------
// Flags
// ---------------------------------------------------------------------------

export type GroupedFlags = Record<FlagStatus, ReportFlag[]>;

const SEVERITY_RANK: Record<FlagSeverity, number> = { blocker: 0, caution: 1, info: 2 };

/** Group flags by status (yes / unknown / no); within a group blockers come first, then by label. */
export function groupFlags(flags: ReportFlag[]): GroupedFlags {
  const groups: GroupedFlags = { yes: [], unknown: [], no: [] };
  for (const f of flags) {
    (groups[f.status] ?? groups.unknown).push(f);
  }
  const bySeverity = (a: ReportFlag, b: ReportFlag) =>
    SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity] || a.label.localeCompare(b.label);
  groups.yes.sort(bySeverity);
  groups.unknown.sort(bySeverity);
  groups.no.sort(bySeverity);
  return groups;
}

export type SeverityPart = "badge" | "border" | "dot";

const SEVERITY_CLASSES: Record<FlagSeverity, Record<SeverityPart, string>> = {
  blocker: {
    badge: "border-red-200 bg-red-50 text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200",
    border: "border-l-red-500",
    dot: "bg-red-500",
  },
  caution: {
    badge:
      "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200",
    border: "border-l-amber-500",
    dot: "bg-amber-500",
  },
  info: {
    badge:
      "border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200",
    border: "border-l-slate-400",
    dot: "bg-slate-400",
  },
};

/** Tailwind classes for a flag severity (blocker red, caution amber, info slate). */
export function severityClass(severity: FlagSeverity, part: SeverityPart = "badge"): string {
  return (SEVERITY_CLASSES[severity] ?? SEVERITY_CLASSES.info)[part];
}

const STATUS_LABELS: Record<FlagStatus, string> = {
  yes: "Applies",
  no: "Does not apply",
  unknown: "Unknown",
};

/** Human label for a flag status. */
export function statusLabel(status: FlagStatus): string {
  return STATUS_LABELS[status] ?? status;
}

const SB9_LABELS: Record<Sb9Eligibility, string> = {
  likely: "Likely eligible",
  conditional: "Conditionally eligible",
  unlikely: "Unlikely eligible",
  not_applicable: "Not applicable",
};

/** Human label for SB 9 eligibility. */
export function sb9Label(eligibility: Sb9Eligibility): string {
  return SB9_LABELS[eligibility] ?? eligibility;
}

// ---------------------------------------------------------------------------
// Envelope
// ---------------------------------------------------------------------------

export type EnvelopeCategory =
  | "Lot"
  | "Density"
  | "Height"
  | "Setbacks"
  | "Floor area & coverage"
  | "Open space & parking"
  | "ADU / JADU"
  | "Informational"
  | "Other";

export const ENVELOPE_CATEGORY_ORDER: readonly EnvelopeCategory[] = [
  "Lot",
  "Density",
  "Height",
  "Setbacks",
  "Floor area & coverage",
  "Open space & parking",
  "ADU / JADU",
  "Informational",
  "Other",
];

const KEY_CATEGORY: Record<string, EnvelopeCategory> = {
  min_lot_area_sqft: "Lot",
  min_lot_width_ft: "Lot",
  max_density_units: "Density",
  lot_area_per_unit_sqft: "Density",
  max_height_ft: "Height",
  max_stories: "Height",
  front_setback_ft: "Setbacks",
  side_setback_ft: "Setbacks",
  rear_setback_ft: "Setbacks",
  max_rfa_sqft: "Floor area & coverage",
  max_far: "Floor area & coverage",
  max_lot_coverage_pct: "Floor area & coverage",
  open_space_sqft: "Open space & parking",
  parking_spaces: "Open space & parking",
  adu_max_sqft: "ADU / JADU",
  adu_height_ft: "ADU / JADU",
  adu_setback_ft: "ADU / JADU",
  jadu_max_sqft: "ADU / JADU",
  // Text-only rows (value null) the rules engine adds for HCR districts and AB 2097 sites.
  hcr_regulations: "Informational",
  ab2097_parking: "Informational",
};

/** Category for an envelope item key; unknown keys are classified by keyword. */
export function envelopeCategory(key: string): EnvelopeCategory {
  const known = KEY_CATEGORY[key];
  if (known) return known;
  const k = key.toLowerCase();
  if (k.includes("adu")) return "ADU / JADU";
  if (k.includes("setback") || k.includes("yard")) return "Setbacks";
  if (k.includes("height") || k.includes("stor")) return "Height";
  if (k.includes("parking") || k.includes("open_space")) return "Open space & parking";
  if (k.includes("far") || k.includes("rfa") || k.includes("coverage") || k.includes("floor")) {
    return "Floor area & coverage";
  }
  if (k.includes("density") || k.includes("unit")) return "Density";
  if (k.includes("lot")) return "Lot";
  return "Other";
}

export interface EnvelopeGroup {
  category: EnvelopeCategory;
  items: EnvelopeItem[];
}

/** Group envelope items by category in a fixed order; empty categories are omitted. */
export function groupEnvelope(items: EnvelopeItem[]): EnvelopeGroup[] {
  const buckets = new Map<EnvelopeCategory, EnvelopeItem[]>();
  for (const item of items) {
    const cat = envelopeCategory(item.key);
    const bucket = buckets.get(cat);
    if (bucket) bucket.push(item);
    else buckets.set(cat, [item]);
  }
  return ENVELOPE_CATEGORY_ORDER.filter((c) => buckets.has(c)).map((category) => ({
    category,
    items: buckets.get(category) ?? [],
  }));
}

// ---------------------------------------------------------------------------
// Misc formatting
// ---------------------------------------------------------------------------

/** "LAMC 12.21.1 A.1" style label for a citation. */
export function citationLabel(citation: Citation): string {
  return `${citation.code} ${citation.section}`.trim();
}

/** Format a number with thousands separators and at most `digits` decimals. */
export function formatNumber(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return value.toLocaleString("en-US", { maximumFractionDigits: digits });
}

/** Format a square-foot quantity, e.g. "7,500 sq ft". */
export function formatSqft(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${formatNumber(value)} sq ft`;
}

/** Format a feet quantity, e.g. "50 ft". */
export function formatFeet(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${formatNumber(value, 1)} ft`;
}

/** Percentage of a parcel covered by a zoning polygon, e.g. "62%". */
export function formatFraction(fraction: number): string {
  return `${Math.round(fraction * 100)}%`;
}

const APN_RE = /^(\d{4})[-\s]?(\d{3})[-\s]?(\d{3})$/;

/** True when the user typed something that looks like an LA County APN. */
export function isApnLike(input: string): boolean {
  return APN_RE.test(input.trim());
}

/** Canonical `5077-019-003` form for an APN typed in any accepted form, or null. */
export function normalizeApn(input: string): string | null {
  const m = APN_RE.exec(input.trim());
  return m ? `${m[1]}-${m[2]}-${m[3]}` : null;
}

/** File name for the "Download JSON" button. */
export function reportFilename(report: Pick<FeasibilityReport, "parcel" | "report_id">): string {
  const apn = report.parcel?.apn?.replace(/[^0-9A-Za-z-]/g, "") || report.report_id;
  return `la-plancheck-${apn}.json`;
}

/** Shorten an ISO timestamp to a readable local date-time; passes through unparseable input. */
export function formatDateTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}
