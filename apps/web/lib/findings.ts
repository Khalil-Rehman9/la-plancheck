/**
 * Pure helpers for the findings panel (no React, no network).
 *
 * The API decides every finding (`lapc_rules.run_checks`); these helpers only group, count, sort,
 * filter and format what it returned.
 */
import type { Finding, FindingStatus, ProposalFact } from "@/lib/plancheck";
import { factLabel, FINDING_STATUSES } from "@/lib/plancheck";

/** Display order of statuses: fail, needs_info, pass, not_applicable. */
export const STATUS_ORDER: Record<FindingStatus, number> = {
  fail: 0,
  needs_info: 1,
  pass: 2,
  not_applicable: 3,
};

export type GroupedFindings = Record<FindingStatus, Finding[]>;

/** Sort by status (fail, needs_info, pass, not_applicable), then rule id; the input is not mutated. */
export function sortFindings(findings: readonly Finding[]): Finding[] {
  return [...findings].sort(
    (a, b) =>
      STATUS_ORDER[a.status] - STATUS_ORDER[b.status] || a.rule_id.localeCompare(b.rule_id),
  );
}

/** Findings by status, each group sorted; every status key is present. */
export function groupFindings(findings: readonly Finding[]): GroupedFindings {
  const groups: GroupedFindings = { fail: [], needs_info: [], pass: [], not_applicable: [] };
  for (const f of sortFindings(findings)) groups[f.status].push(f);
  return groups;
}

/** Count per status; every status key is present (zero when absent). */
export function countByStatus(findings: readonly Finding[]): Record<FindingStatus, number> {
  const counts: Record<FindingStatus, number> = { fail: 0, needs_info: 0, pass: 0, not_applicable: 0 };
  for (const f of findings) counts[f.status] += 1;
  return counts;
}

export type StatusFilter = "all" | FindingStatus;

/** Findings matching the filter, sorted. `"all"` keeps everything. */
export function filterFindings(findings: readonly Finding[], filter: StatusFilter): Finding[] {
  const sorted = sortFindings(findings);
  return filter === "all" ? sorted : sorted.filter((f) => f.status === filter);
}

/** Findings with at least one sheet reference on `pageIndex`, sorted. */
export function findingsForSheet(findings: readonly Finding[], pageIndex: number): Finding[] {
  return sortFindings(findings).filter((f) => f.sheet_refs.some((r) => r.page_index === pageIndex));
}

/** Statuses that occur in `findings`, in display order. */
export function presentStatuses(findings: readonly Finding[]): FindingStatus[] {
  const counts = countByStatus(findings);
  return FINDING_STATUSES.filter((s) => counts[s] > 0);
}

const SINGULAR_UNITS: Record<string, string> = { spaces: "space", units: "unit", stories: "story" };

function formatQuantity(value: number | string | null, unit: string | null): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") {
    const text = value.toLocaleString("en-US", { maximumFractionDigits: 2 });
    const u = unit && value === 1 ? (SINGULAR_UNITS[unit.toLowerCase()] ?? unit) : unit;
    return u ? `${text} ${u}` : text;
  }
  return unit ? `${value} ${unit}` : value;
}

/** "measured" text for a finding, e.g. "34.5 ft"; "not read" when nothing was measured. */
export function measuredText(finding: Pick<Finding, "measured" | "unit" | "status">): string {
  if (finding.measured === null || finding.measured === undefined) {
    return finding.status === "needs_info" ? "not read" : "—";
  }
  return formatQuantity(finding.measured, finding.unit);
}

/** "limit" text for a finding, e.g. "33 ft". */
export function limitText(finding: Pick<Finding, "limit" | "unit">): string {
  return formatQuantity(finding.limit, finding.unit);
}

const MISSING_RE = /Missing fact\(s\):\s*([^.]+)\.?/i;

/**
 * Fact keys a `needs_info` finding is waiting for: the keys the check named in its message
 * ("Missing fact(s): a, b."), else the finding's fact keys whose extracted fact is `needs_info`,
 * else (nothing extracted at all) the primary fact key. Empty for other statuses.
 */
export function missingFactKeys(
  finding: Pick<Finding, "status" | "message" | "fact_keys">,
  facts: readonly ProposalFact[] = [],
): string[] {
  if (finding.status !== "needs_info") return [];
  const m = MISSING_RE.exec(finding.message);
  if (m) {
    const keys = m[1]
      .split(/[,;]\s*/)
      .map((k) => k.trim())
      .filter(Boolean);
    if (keys.length > 0) return keys;
  }
  const needsInfo = new Set(facts.filter((f) => f.status === "needs_info").map((f) => f.key));
  const fromFacts = finding.fact_keys.filter((k) => needsInfo.has(k));
  if (fromFacts.length > 0) return fromFacts;
  return finding.fact_keys.length > 0 ? [finding.fact_keys[0]] : [];
}

/** Human labels for `missingFactKeys`. */
export function missingFactLabels(
  finding: Pick<Finding, "status" | "message" | "fact_keys">,
  facts: readonly ProposalFact[] = [],
): string[] {
  return missingFactKeys(finding, facts).map(factLabel);
}

/** Distinct `(page_index, sheet_number)` pairs a finding refers to, in order of first appearance. */
export function sheetRefPages(
  finding: Pick<Finding, "sheet_refs">,
): Array<{ page_index: number; sheet_number: string | null; sheet_title: string | null }> {
  const seen = new Set<number>();
  const out: Array<{ page_index: number; sheet_number: string | null; sheet_title: string | null }> =
    [];
  for (const r of finding.sheet_refs) {
    if (seen.has(r.page_index)) continue;
    seen.add(r.page_index);
    out.push({ page_index: r.page_index, sheet_number: r.sheet_number, sheet_title: r.sheet_title });
  }
  return out;
}
