"use client";

import { useState } from "react";
import { Info } from "lucide-react";

import { CitationChip } from "@/components/report/CitationChip";
import { NeedsVerificationBadge } from "@/components/report/EnvelopeTable";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  countByStatus,
  filterFindings,
  limitText,
  measuredText,
  missingFactLabels,
  sheetRefPages,
  type StatusFilter,
} from "@/lib/findings";
import { pageForFinding } from "@/lib/markups";
import {
  FINDING_STATUSES,
  findingStatusLabel,
  type Finding,
  type Markup,
  type ProposalFact,
} from "@/lib/plancheck";
import { cn } from "@/lib/utils";
import { StatusBadge, statusClass } from "./StatusBadge";

interface FindingsPanelProps {
  findings: Finding[];
  facts: ProposalFact[];
  markups: Markup[];
  selectedFindingId: string | null;
  /** Select a finding (row click) without changing the sheet. */
  onSelect: (findingId: string | null) => void;
  /** Show `pageIndex` in the viewer and highlight `findingId`'s markups. */
  onJump: (pageIndex: number, findingId: string | null) => void;
}

/**
 * Findings list with status filter chips. Every row carries `data-finding-row` and `data-status`;
 * clicking a row jumps the viewer to the finding's sheet (its first markup, else its first
 * sheet reference) and highlights the markups. Rules decide; this panel only displays.
 */
export function FindingsPanel({
  findings,
  facts,
  markups,
  selectedFindingId,
  onSelect,
  onJump,
}: FindingsPanelProps) {
  const [filter, setFilter] = useState<StatusFilter>("all");
  const counts = countByStatus(findings);
  const rows = filterFindings(findings, filter);

  function rowPage(f: Finding): number | null {
    return pageForFinding(markups, f.finding_id) ?? f.sheet_refs[0]?.page_index ?? null;
  }

  function activate(f: Finding) {
    const page = rowPage(f);
    if (page === null) onSelect(f.finding_id);
    else onJump(page, f.finding_id);
  }

  return (
    <Card data-findings-panel={findings.length}>
      <CardHeader>
        <CardTitle>Findings</CardTitle>
        <CardDescription>
          Decided by the versioned rule pack from the facts above, never by the model. A
          &quot;pass&quot; is a pre-check result against one rule, not a clearance.
        </CardDescription>
        <div className="flex flex-wrap gap-1.5 pt-1" role="group" aria-label="Filter by status">
          <FilterChip
            active={filter === "all"}
            onClick={() => setFilter("all")}
            label="All"
            count={findings.length}
            status="all"
          />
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
      </CardHeader>
      <CardContent>
        {rows.length === 0 ? (
          <p className="text-sm text-muted-foreground">No findings with this status.</p>
        ) : (
          <ul className="divide-y">
            {rows.map((f) => {
              const selected = f.finding_id === selectedFindingId;
              const missing = missingFactLabels(f, facts);
              return (
                <li
                  key={f.finding_id}
                  data-finding-row={f.finding_id}
                  data-status={f.status}
                  data-selected={selected ? "true" : "false"}
                  className={cn(
                    "-mx-2 cursor-pointer rounded-md px-2 py-3 transition-colors hover:bg-accent/60",
                    selected && "bg-accent",
                  )}
                  onClick={() => activate(f)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      activate(f);
                    }
                  }}
                  tabIndex={0}
                  role="button"
                  aria-pressed={selected}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge status={f.status} />
                    <span className="font-medium">{f.title}</span>
                    <span className="ml-auto font-mono text-[11px] text-muted-foreground">
                      {f.finding_id} · {f.rule_id}
                    </span>
                  </div>
                  <dl className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-sm">
                    <div className="flex gap-1">
                      <dt className="text-muted-foreground">Measured</dt>
                      <dd className="font-mono">{measuredText(f)}</dd>
                    </div>
                    <div className="flex gap-1">
                      <dt className="text-muted-foreground">Limit</dt>
                      <dd className="font-mono">{limitText(f)}</dd>
                    </div>
                  </dl>
                  <p className="mt-1.5 text-sm">{f.message}</p>
                  {f.status === "needs_info" && (
                    <p className="mt-1 flex items-start gap-1.5 text-xs text-amber-800 dark:text-amber-200">
                      <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                      <span>
                        Needs info:{" "}
                        {missing.length > 0
                          ? `the drawings did not state ${missing.join(", ")} clearly enough, so nothing was guessed.`
                          : "a required fact could not be read from the drawings, so nothing was guessed."}{" "}
                        Dimension it on the plans or enter it to resolve this check.
                      </span>
                    </p>
                  )}
                  <p className="mt-1 text-xs text-muted-foreground">{f.explanation}</p>
                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    <CitationChip citation={f.citation} />
                    {f.review_status === "needs_verification" && <NeedsVerificationBadge />}
                    {sheetRefPages(f).map((p) => (
                      <button
                        key={p.page_index}
                        type="button"
                        className="rounded border px-1.5 py-0.5 font-mono text-[11px] hover:bg-accent"
                        data-sheet-ref={p.page_index}
                        onClick={(e) => {
                          e.stopPropagation();
                          onJump(p.page_index, f.finding_id);
                        }}
                        title={p.sheet_title ?? undefined}
                      >
                        {p.sheet_number ?? `p.${p.page_index + 1}`}
                      </button>
                    ))}
                    {f.sheet_refs.length === 0 && (
                      <span className="text-[11px] text-muted-foreground">
                        decided from site data only; no sheet reference
                      </span>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </CardContent>
    </Card>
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
        "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs transition-colors",
        status === "all" ? "bg-background" : statusClass(status),
        active ? "ring-2 ring-ring/60" : "opacity-80 hover:opacity-100",
      )}
    >
      {label}
      <span className="font-mono">{count}</span>
    </button>
  );
}
