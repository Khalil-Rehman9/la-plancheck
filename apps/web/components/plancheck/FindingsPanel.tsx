"use client";

import { useState } from "react";

import { CitationChip } from "@/components/report/CitationChip";
import { NeedsVerificationBadge } from "@/components/report/EnvelopeTable";
import {
  countByStatus,
  filterFindings,
  limitText,
  measuredText,
  missingFactLabels,
  sheetRefPages,
  sortFindings,
  type StatusFilter,
} from "@/lib/findings";
import { pageForFinding } from "@/lib/markups";
import {
  FINDING_STATUSES,
  findingStatusLabel,
  type Finding,
  type Markup,
  type ProposalFact,
  type RuleCategory,
} from "@/lib/plancheck";
import { cn } from "@/lib/utils";
import { StatusBadge, statusClass } from "./StatusBadge";

const CATEGORY_LABELS: Record<RuleCategory, string> = {
  lot: "Lot",
  density: "Density",
  height: "Height",
  setback: "Setbacks",
  floor_area: "Floor area",
  lot_coverage: "Lot coverage",
  open_space: "Open space",
  parking: "Parking",
  adu: "Accessory dwelling units",
  sb9: "SB 9",
  informational: "Informational",
};

/** Human label for a finding category. */
export function categoryLabel(category: string): string {
  return (CATEGORY_LABELS as Record<string, string>)[category] ?? category.replace(/_/g, " ");
}

interface CategoryGroup {
  category: string;
  items: Finding[];
}

/** Group findings by category; categories with the worst status come first, items sorted by status. */
export function groupByCategory(findings: readonly Finding[]): CategoryGroup[] {
  const sorted = sortFindings(findings);
  const groups = new Map<string, Finding[]>();
  for (const f of sorted) {
    const bucket = groups.get(f.category);
    if (bucket) bucket.push(f);
    else groups.set(f.category, [f]);
  }
  return Array.from(groups, ([category, items]) => ({ category, items }));
}

interface FindingsPanelProps {
  findings: Finding[];
  facts: ProposalFact[];
  markups: Markup[];
  selectedFindingId: string | null;
  /** Select a finding (row click) without changing the sheet. */
  onSelect: (findingId: string | null) => void;
  /** Show `pageIndex` in the viewer and highlight `findingId`'s markups. */
  onJump: (pageIndex: number, findingId: string | null) => void;
  className?: string;
}

/**
 * Findings inspector: a status filter, then findings grouped by category with the most serious
 * first. Clicking a row jumps the viewer to the finding's sheet and opens its details. Every row
 * carries `data-finding-row` and `data-status`. Rules decide; this panel only displays.
 */
export function FindingsPanel({
  findings,
  facts,
  markups,
  selectedFindingId,
  onSelect,
  onJump,
  className,
}: FindingsPanelProps) {
  const [filter, setFilter] = useState<StatusFilter>("all");
  const counts = countByStatus(findings);
  const groups = groupByCategory(filterFindings(findings, filter));

  function rowPage(f: Finding): number | null {
    return pageForFinding(markups, f.finding_id) ?? f.sheet_refs[0]?.page_index ?? null;
  }

  function activate(f: Finding) {
    if (f.finding_id === selectedFindingId) {
      onSelect(null);
      return;
    }
    const page = rowPage(f);
    if (page === null) onSelect(f.finding_id);
    else onJump(page, f.finding_id);
  }

  return (
    <div className={cn("flex min-h-0 flex-col", className)} data-findings-panel={findings.length}>
      <div className="shrink-0 border-b px-3 py-2">
        <div
          role="group"
          aria-label="Filter by status"
          className="flex gap-0.5 rounded-lg bg-muted p-0.5 text-xs"
        >
          <FilterChip active={filter === "all"} onClick={() => setFilter("all")} label="All" count={findings.length} status="all" />
          {FINDING_STATUSES.map((status) => (
            <FilterChip
              key={status}
              active={filter === status}
              onClick={() => setFilter(status)}
              label={findingStatusLabel(status)}
              count={counts[status]}
              status={status}
            />
          ))}
        </div>
      </div>

      {groups.length === 0 ? (
        <p className="p-4 text-sm text-muted-foreground">No findings with this status.</p>
      ) : (
        <ul className="scrollbar-thin min-h-0 flex-1 overflow-y-auto">
          {groups.map((group) => (
            <li key={group.category}>
              <div className="sticky top-0 z-10 flex items-baseline justify-between border-b bg-muted/70 px-3 py-1.5 text-[11px] font-semibold tracking-wider text-muted-foreground uppercase backdrop-blur">
                {categoryLabel(group.category)}
                <span className="tnum font-normal">{group.items.length}</span>
              </div>
              <ul className="divide-y">
                {group.items.map((f) => (
                  <FindingRow
                    key={f.finding_id}
                    finding={f}
                    facts={facts}
                    selected={f.finding_id === selectedFindingId}
                    onActivate={() => activate(f)}
                    onJump={onJump}
                  />
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function FindingRow({
  finding: f,
  facts,
  selected,
  onActivate,
  onJump,
}: {
  finding: Finding;
  facts: ProposalFact[];
  selected: boolean;
  onActivate: () => void;
  onJump: (pageIndex: number, findingId: string | null) => void;
}) {
  const pages = sheetRefPages(f);
  const missing = f.status === "needs_info" ? missingFactLabels(f, facts) : [];
  return (
    <li
      data-finding-row={f.finding_id}
      data-status={f.status}
      data-selected={selected ? "true" : "false"}
      className={cn(
        "relative cursor-pointer py-3 pr-3 pl-4 transition-colors hover:bg-accent/40",
        selected && "bg-accent/60 hover:bg-accent/60",
      )}
      onClick={onActivate}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onActivate();
        }
      }}
      tabIndex={0}
      role="button"
      aria-expanded={selected}
    >
      <span
        className={cn("absolute inset-y-0 left-0 w-[3px]", statusClass(f.status, "dot"))}
        aria-hidden="true"
      />
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <StatusBadge status={f.status} />
          <p className="mt-1.5 text-sm leading-5 font-medium">{f.title}</p>
          <p className="tnum mt-1 text-xs text-muted-foreground">
            {f.status === "needs_info" ? (
              <>Not read from the drawings · Limit {limitText(f)}</>
            ) : f.status === "not_applicable" ? (
              <>Does not apply to this project</>
            ) : (
              <>
                Measured <span className="font-medium text-foreground/80">{measuredText(f)}</span> · Limit{" "}
                <span className="font-medium text-foreground/80">{limitText(f)}</span>
              </>
            )}
          </p>
        </div>
        {pages[0] && (
          <button
            type="button"
            className="tnum shrink-0 rounded-md border bg-card px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground hover:border-foreground/30 hover:text-foreground"
            data-sheet-ref={pages[0].page_index}
            onClick={(e) => {
              e.stopPropagation();
              onJump(pages[0].page_index, f.finding_id);
            }}
            title={pages[0].sheet_title ?? undefined}
          >
            {pages[0].sheet_number ?? `p.${pages[0].page_index + 1}`}
          </button>
        )}
      </div>

      {selected && (
        <div className="mt-3 space-y-3 text-sm" data-finding-detail={f.finding_id}>
          <p className="leading-6">{f.message}</p>
          {f.status === "needs_info" && (
            <p className="rounded-md bg-warn-soft px-3 py-2 text-xs leading-5 text-warn">
              {missing.length > 0
                ? `The drawings did not state ${missing.join(", ")} clearly enough, so nothing was guessed.`
                : "A required fact could not be read from the drawings, so nothing was guessed."}{" "}
              Dimension it on the plans to resolve this check.
            </p>
          )}
          <details className="group text-xs">
            <summary className="cursor-pointer list-none text-muted-foreground underline-offset-4 hover:text-foreground hover:underline [&::-webkit-details-marker]:hidden">
              <span className="group-open:hidden">Show rule and code section</span>
              <span className="hidden group-open:inline">Hide rule and code section</span>
            </summary>
            <div className="mt-2 rounded-md border bg-muted/40 px-3 py-2.5 leading-5">
              <p className="text-foreground/90">{f.explanation}</p>
              <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
                <CitationChip citation={f.citation} />
                {f.review_status === "needs_verification" && <NeedsVerificationBadge />}
              </div>
            </div>
          </details>
          {pages.length > 1 && (
            <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
              On sheets
              {pages.map((p) => (
                <button
                  key={p.page_index}
                  type="button"
                  className="tnum rounded-md border bg-card px-1.5 py-0.5 text-[11px] font-medium hover:border-foreground/30"
                  data-sheet-ref={p.page_index}
                  onClick={(e) => {
                    e.stopPropagation();
                    onJump(p.page_index, f.finding_id);
                  }}
                >
                  {p.sheet_number ?? `p.${p.page_index + 1}`}
                </button>
              ))}
            </div>
          )}
          {f.sheet_refs.length === 0 && (
            <p className="text-xs text-muted-foreground">Decided from site data only; no sheet reference.</p>
          )}
        </div>
      )}
    </li>
  );
}

function FilterChip({
  active,
  onClick,
  label,
  count,
  status,
}: {
  active: boolean;
  onClick: () => void;
  label: string;
  count: number;
  status: StatusFilter;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      data-filter={status}
      className={cn(
        "flex flex-1 items-center justify-center gap-1 rounded-md px-1.5 py-1 whitespace-nowrap transition-colors",
        active ? "bg-card font-medium text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground",
      )}
    >
      {label}
      <span className={cn("tnum", active && status !== "all" && statusClass(status, "text"))}>{count}</span>
    </button>
  );
}
