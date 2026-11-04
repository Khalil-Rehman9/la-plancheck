/**
 * Pure helpers that turn a feasibility report into the headline numbers and flag groups the
 * report page shows first. No React, no network; covered by `pnpm test`.
 */
import type { Citation, EnvelopeItem, FeasibilityReport, ReportFlag } from "@/lib/api";
import { formatFeet, formatNumber, formatSqft } from "@/lib/zoning";

/** One tile in the key-numbers strip. */
export interface KeyNumber {
  key: string;
  label: string;
  value: string;
  detail: string | null;
  citation: Citation | null;
  unverified: boolean;
}

/**
 * Split a rule's `value_text` into the headline value and its qualifier, e.g.
 * "33 ft (28 ft where roof slope < 25%)" -> { primary: "33 ft", rest: "28 ft where roof slope < 25%" }.
 */
export function splitValueText(text: string): { primary: string; rest: string | null } {
  const t = text.trim();
  const separators = ["; ", " (", " - ", " – ", " — "];
  let index = -1;
  let separator = "";
  for (const s of separators) {
    const i = t.indexOf(s);
    if (i > 0 && (index === -1 || i < index)) {
      index = i;
      separator = s;
    }
  }
  if (index === -1) return { primary: t, rest: null };
  let rest = t.slice(index + separator.length).trim();
  if (separator === " (" && rest.endsWith(")")) rest = rest.slice(0, -1).trim();
  return { primary: t.slice(0, index).trim(), rest: rest.length > 0 ? rest : null };
}

/** How an envelope row is shown: the headline value and a one-line qualifier. */
export interface EnvelopeDisplay {
  primary: string;
  qualifier: string | null;
}

const COUNT_UNITS: Record<string, [string, string]> = {
  units: ["unit", "units"],
  "unit(s)": ["unit", "units"],
  spaces: ["space", "spaces"],
  stories: ["story", "stories"],
};

function unitLabel(unit: string, n: number): string {
  const pair = COUNT_UNITS[unit.toLowerCase()];
  return pair ? (n === 1 ? pair[0] : pair[1]) : unit;
}

/**
 * Headline value for an envelope row. Numeric rules show the number with its unit
 * ("17,553 sq ft") and keep the rule's own wording as the qualifier ("0.45 × 39,005.8 sq ft");
 * text-only rules split their text on the first qualifier separator.
 */
export function envelopeDisplay(
  item: Pick<EnvelopeItem, "value" | "unit" | "value_text">,
): EnvelopeDisplay {
  const n = itemNumber(item);
  const text = item.value_text.replace(/\s+x\s+/g, " × ").trim();
  if (n === null || !item.unit) {
    const split = splitValueText(text);
    return { primary: split.primary, qualifier: split.rest };
  }
  const decimals = Number.isInteger(n) ? 0 : n >= 100 ? 0 : 2;
  const primary = `${formatNumber(n, decimals)} ${unitLabel(item.unit, n)}`;
  const escape = (t: string) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const unitAlternatives = [
    escape(item.unit),
    ...(COUNT_UNITS[item.unit.toLowerCase()] ?? []).map(escape),
    "unit\\(s\\)",
    "sq ft",
    "ft",
    "%",
  ]
    .sort((a, b) => b.length - a.length)
    .join("|");
  const numberText = n.toLocaleString("en-US", { maximumFractionDigits: 2 });
  const leading = new RegExp(
    `^(?:up to\\s+)?${escape(numberText)}(?:\\.0+)?\\s*(?:${unitAlternatives})?\\s*`,
    "i",
  );
  let rest = text.replace(leading, "").trim();
  if (rest === text) {
    // The text does not start with the number (e.g. "0.45 × lot area = 17,552 sq ft"): keep it all.
    return { primary, qualifier: rest.toLowerCase() === primary.toLowerCase() ? null : rest };
  }
  if (/^(×|x\s|=|of\s|per\s)/i.test(rest)) {
    // The number is part of an expression ("5,000 sq ft of lot area per unit"): keep the whole text.
    return { primary, qualifier: text };
  }
  rest = rest
    .replace(/^[;:,-]\s*/, "")
    .replace(/^\(([\s\S]*)\)$/, "$1")
    .replace(/^\(([^)]*(?:\([^)]*\))?[^)]*)\)\s*[-–]\s*/, "$1 · ")
    .trim();
  return { primary, qualifier: rest.length > 0 ? rest : null };
}

const KEEP_UPPER = new Set(["CA", "N", "S", "E", "W", "NE", "NW", "SE", "SW", "II", "III", "IV"]);

/**
 * Turn an all-caps assessor address into title case ("605 S IRVING BLVD" -> "605 S Irving Blvd").
 * Mixed-case input is returned unchanged.
 */
export function titleCaseAddress(text: string): string {
  const t = text.trim();
  if (t !== t.toUpperCase() || !/[A-Z]/.test(t)) return t;
  return t
    .toLowerCase()
    .split(/(\s+|,)/)
    .map((part) => {
      const upper = part.toUpperCase();
      if (KEEP_UPPER.has(upper)) return upper;
      if (/^\d+(st|nd|rd|th)$/i.test(part)) return part.toLowerCase();
      return part.replace(/^[a-z]/, (c) => c.toUpperCase());
    })
    .join("");
}

/** Numeric value of an envelope item, or null when it is text-only. */
export function itemNumber(item: Pick<EnvelopeItem, "value"> | null | undefined): number | null {
  return item && typeof item.value === "number" && Number.isFinite(item.value) ? item.value : null;
}

function feetOrText(item: EnvelopeItem): string {
  const n = itemNumber(item);
  return n !== null ? formatFeet(n) : splitValueText(item.value_text).primary;
}

/**
 * The five or six numbers a reader wants first: lot area, height, floor area, setbacks, parking
 * and the ADU size cap. Missing rules simply produce fewer tiles.
 */
export function keyNumbers(
  report: Pick<FeasibilityReport, "envelope" | "parcel">,
): KeyNumber[] {
  const byKey = new Map(report.envelope.items.map((item) => [item.key, item]));
  const tiles: KeyNumber[] = [
    {
      key: "lot_area",
      label: "Lot area",
      value: formatSqft(report.parcel.lot_area_sqft),
      detail:
        report.parcel.lot_area_source === "assessor"
          ? "Assessor record"
          : "Measured from the parcel outline",
      citation: null,
      unverified: false,
    },
  ];

  const height = byKey.get("max_height_ft");
  if (height) {
    const split = splitValueText(height.value_text);
    tiles.push({
      key: "max_height",
      label: "Max height",
      value: feetOrText(height),
      detail: split.rest,
      citation: height.citation,
      unverified: height.review_status === "needs_verification",
    });
  }

  const rfa = byKey.get("max_rfa_sqft");
  const far = byKey.get("max_far");
  if (rfa || far) {
    const item = (rfa ?? far) as EnvelopeItem;
    const n = itemNumber(rfa);
    const farText = far ? splitValueText(far.value_text).primary.replace(/\bx\b/g, "×") : null;
    tiles.push({
      key: "max_floor_area",
      label: "Max floor area",
      value: n !== null ? formatSqft(n) : splitValueText(item.value_text).primary,
      detail: n !== null ? farText : splitValueText(item.value_text).rest,
      citation: item.citation,
      unverified: item.review_status === "needs_verification",
    });
  }

  const front = byKey.get("front_setback_ft");
  const side = byKey.get("side_setback_ft");
  const rear = byKey.get("rear_setback_ft");
  const setbacks = [front, side, rear].filter((i): i is EnvelopeItem => !!i);
  if (setbacks.length > 0) {
    const part = (item: EnvelopeItem | undefined) => {
      if (!item) return "—";
      const n = itemNumber(item);
      return n !== null ? formatNumber(n, 1) : splitValueText(item.value_text).primary;
    };
    tiles.push({
      key: "setbacks",
      label: "Setbacks",
      value: `${part(front)} · ${part(side)} · ${part(rear)} ft`,
      detail: "front · side · rear",
      citation: setbacks[0].citation,
      unverified: setbacks.some((i) => i.review_status === "needs_verification"),
    });
  }

  const parking = byKey.get("parking_spaces");
  if (parking) {
    const n = itemNumber(parking);
    const split = splitValueText(parking.value_text);
    tiles.push({
      key: "parking",
      label: "Parking",
      value: n !== null ? `${formatNumber(n)} ${n === 1 ? "space" : "spaces"}` : split.primary,
      detail: n !== null ? split.primary.replace(/^[\d.,]+\s*/, "") || split.rest : split.rest,
      citation: parking.citation,
      unverified: parking.review_status === "needs_verification",
    });
  }

  const adu = byKey.get("adu_max_sqft");
  if (adu) {
    const n = itemNumber(adu);
    const split = splitValueText(adu.value_text);
    tiles.push({
      key: "adu",
      label: "ADU up to",
      value: n !== null ? formatSqft(n) : split.primary.replace(/^up to\s+/i, ""),
      detail: split.rest,
      citation: adu.citation,
      unverified: adu.review_status === "needs_verification",
    });
  }

  return tiles.slice(0, 6);
}

/**
 * Flags that describe where the parcel is rather than a constraint on it. They are shown as
 * parcel facts, not as overlays; `sb9` and `adu` have their own cards.
 */
export const CONTEXT_FLAG_KEYS: ReadonlySet<string> = new Set([
  "city_boundary",
  "community_plan_area",
  "council_district",
  "sb9",
  "adu",
]);

export interface FlagBuckets {
  /** Overlays and hazards that intersect the lot, most serious first. */
  applies: ReportFlag[];
  /** Context flags that apply (community plan, council district, city boundary). */
  context: ReportFlag[];
  /** Checked and not present. */
  absent: ReportFlag[];
  /** Could not be evaluated (layer not loaded). */
  unknown: ReportFlag[];
}

const SEVERITY_RANK = { blocker: 0, caution: 1, info: 2 } as const;

/** Group flags for display; context flags are kept apart from real overlays. */
export function flagBuckets(flags: readonly ReportFlag[]): FlagBuckets {
  const buckets: FlagBuckets = { applies: [], context: [], absent: [], unknown: [] };
  for (const flag of flags) {
    const isContext = CONTEXT_FLAG_KEYS.has(flag.key);
    if (flag.status === "yes") (isContext ? buckets.context : buckets.applies).push(flag);
    else if (flag.status === "no") {
      if (!isContext) buckets.absent.push(flag);
    } else if (!isContext) buckets.unknown.push(flag);
  }
  const bySeverity = (a: ReportFlag, b: ReportFlag) =>
    SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity] || a.label.localeCompare(b.label);
  buckets.applies.sort(bySeverity);
  buckets.absent.sort((a, b) => a.label.localeCompare(b.label));
  buckets.unknown.sort((a, b) => a.label.localeCompare(b.label));
  return buckets;
}

const NAME_ATTRIBUTES = [
  "name",
  "NAME",
  "Name",
  "HPOZ_NAME",
  "hpoz_name",
  "CPA_NAME",
  "CPA",
  "PLAN_NAME",
  "SP_NAME",
  "SPECIFIC_PLAN",
  "CPIO_NAME",
  "DISTRICT",
  "District",
  "district",
  "CD",
  "HAZ_CLASS",
  "FHSZ",
  "ZONE_CLASS",
  "label",
  "title",
];

/** A short proper name for a flag from its source attributes (e.g. the HPOZ name), or null. */
export function flagDetail(flag: Pick<ReportFlag, "attributes">): string | null {
  const attrs = flag.attributes ?? {};
  for (const key of NAME_ATTRIBUTES) {
    const value = attrs[key];
    if (typeof value === "string" && value.trim().length > 0) return value.trim();
    if (typeof value === "number" && Number.isFinite(value)) return String(value);
  }
  return null;
}

/** Short label for a flag: strips a trailing parenthetical such as "(HPOZ)" when the label is long. */
export function shortFlagLabel(label: string): string {
  const stripped = label.replace(/\s*\([^)]*\)\s*$/, "").trim();
  return stripped.length >= 4 ? stripped : label;
}

/** The overlays worth naming in the page header: blockers and cautions that apply, at most three. */
export function headlineFlags(flags: readonly ReportFlag[]): ReportFlag[] {
  return flagBuckets(flags)
    .applies.filter((f) => f.severity !== "info")
    .slice(0, 3);
}
