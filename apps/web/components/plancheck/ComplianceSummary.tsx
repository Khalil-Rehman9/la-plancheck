"use client";

import { ArrowRight } from "lucide-react";

import { limitText, measuredText, sheetRefPages, sortFindings } from "@/lib/findings";
import { pageForFinding } from "@/lib/markups";
import {
  FINDING_STATUSES,
  findingStatusLabel,
  summariseStats,
  type Finding,
  type FindingStatus,
  type PlanCheckReport,
} from "@/lib/plancheck";
import { cn } from "@/lib/utils";
import { StatusDot, statusClass } from "./StatusBadge";

interface ComplianceSummaryProps {
  report: PlanCheckReport;
  onJump: (pageIndex: number, findingId: string | null) => void;
}

/** The checks that need attention first: failures, then needs-info items, most serious first. */
export function attentionFindings(findings: readonly Finding[], limit = 5): Finding[] {
  return sortFindings(findings)
    .filter((f) => f.status === "fail" || f.status === "needs_info")
    .slice(0, limit);
}

/** Results at a glance: counts by status and the checks to look at first. */
export function ComplianceSummary({ report, onJump }: ComplianceSummaryProps) {
  const stats = report.stats ?? summariseStats(report);
  const attention = attentionFindings(report.findings);
  const total = report.findings.length;
  const checked = total - stats.findings.not_applicable;

  function jumpTo(f: Finding) {
    const page = pageForFinding(report.markups, f.finding_id) ?? sheetRefPages(f)[0]?.page_index ?? null;
    if (page !== null) onJump(page, f.finding_id);
  }

  return (
    <section
      data-stats
      aria-label="Results at a glance"
      className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]"
    >
      <div className="flex flex-col rounded-xl border bg-card">
        <dl className="grid grid-cols-2 gap-px bg-border sm:grid-cols-4 lg:grid-cols-2">
          {FINDING_STATUSES.map((status: FindingStatus) => (
            <div key={status} className="bg-card px-4 py-3.5 first:rounded-tl-xl" data-stat={status}>
              <dt className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                <StatusDot status={status} />
                {findingStatusLabel(status)}
              </dt>
              <dd
                className={cn(
                  "tnum mt-1 text-2xl font-semibold leading-8",
                  stats.findings[status] > 0 ? statusClass(status, "text") : "text-muted-foreground/60",
                )}
              >
                {stats.findings[status]}
              </dd>
            </div>
          ))}
        </dl>
        <p className="tnum border-t px-4 py-2.5 text-xs text-muted-foreground">
          {checked} of {total} checks evaluated · {stats.facts.ok} facts read from the drawings
          {stats.facts.needs_info > 0 && `, ${stats.facts.needs_info} left as needs info`}
        </p>
      </div>

      <div className="rounded-xl border bg-card">
        <div className="flex items-baseline justify-between gap-3 border-b px-5 py-3">
          <h2 className="text-sm font-semibold">Look at these first</h2>
          <span className="text-xs text-muted-foreground">Rules decide; nothing here is an approval.</span>
        </div>
        {attention.length === 0 ? (
          <p className="px-5 py-4 text-sm text-muted-foreground">
            No failing or unresolved checks. {stats.findings.pass} checks passed against the rule pack.
          </p>
        ) : (
          <ol className="divide-y">
            {attention.map((f) => {
              const page = sheetRefPages(f)[0];
              return (
                <li key={f.finding_id}>
                  <button
                    type="button"
                    onClick={() => jumpTo(f)}
                    data-attention={f.finding_id}
                    className="group flex w-full items-center gap-3 px-5 py-2.5 text-left transition-colors hover:bg-accent/40"
                  >
                    <StatusDot status={f.status} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-medium">{f.title}</span>
                      <span className="tnum block text-xs text-muted-foreground">
                        {f.status === "needs_info"
                          ? `Not read from the drawings · limit ${limitText(f)}`
                          : `Measured ${measuredText(f)} · limit ${limitText(f)}`}
                      </span>
                    </span>
                    {page && (
                      <span className="tnum shrink-0 text-xs text-muted-foreground">
                        {page.sheet_number ?? `p.${page.page_index + 1}`}
                      </span>
                    )}
                    <ArrowRight
                      className="size-3.5 shrink-0 text-muted-foreground/50 transition-colors group-hover:text-foreground"
                      aria-hidden="true"
                    />
                  </button>
                </li>
              );
            })}
          </ol>
        )}
      </div>
    </section>
  );
}
