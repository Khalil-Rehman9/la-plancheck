"use client";

import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, ChevronDown } from "lucide-react";

import { DisclaimerBanner } from "@/components/report/DisclaimerBanner";
import { ReportView } from "@/components/report/ReportView";
import { SummaryCard } from "@/components/report/SummaryCard";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { pageWithMostMarkups } from "@/lib/markups";
import {
  findingStatusLabel,
  formatBytes,
  PROJECT_TYPE_LABELS,
  summariseStats,
  type FindingStatus,
  type PlanCheckReport,
} from "@/lib/plancheck";
import { formatDateTime } from "@/lib/zoning";
import { CommonlyCitedPanel } from "./CommonlyCitedPanel";
import { FactsPanel } from "./FactsPanel";
import { FindingsPanel } from "./FindingsPanel";
import { PlanCheckActions } from "./PlanCheckActions";
import { statusClass } from "./StatusBadge";

/** PDF.js needs the DOM; the viewer is rendered on the client only. */
const SheetViewer = dynamic(() => import("./SheetViewer"), {
  ssr: false,
  loading: () => <Skeleton className="h-[60vh] w-full rounded-lg" aria-label="Loading the sheet viewer" />,
});

/** Initial page from `?sheet=`, else the page with the most markups (ties -> lowest). */
export function initialPage(report: PlanCheckReport, sheetParam: string | null): number {
  const pages = report.sheets.map((s) => s.page_index);
  if (sheetParam !== null && sheetParam !== "") {
    const n = Number(sheetParam);
    if (Number.isInteger(n) && pages.includes(n)) return n;
  }
  const best = pageWithMostMarkups(report.markups, pages[0] ?? 0);
  return pages.includes(best) ? best : (pages[0] ?? 0);
}

/** Initial finding from `?finding=` when it exists in the report. */
export function initialFinding(report: PlanCheckReport, findingParam: string | null): string | null {
  if (!findingParam) return null;
  return report.findings.some((f) => f.finding_id === findingParam) ? findingParam : null;
}

/** Write `?sheet=&finding=` into the address bar without a navigation. */
function syncUrl(page: number, findingId: string | null) {
  if (typeof window === "undefined") return;
  const url = new URL(window.location.href);
  url.searchParams.set("sheet", String(page));
  if (findingId) url.searchParams.set("finding", findingId);
  else url.searchParams.delete("finding");
  window.history.replaceState(window.history.state, "", url);
}

/** The full plan-check report: viewer, findings, facts, commonly cited, summary, site feasibility. */
export function PlanCheckReportView({ report }: { report: PlanCheckReport }) {
  const searchParams = useSearchParams();
  const [page, setPage] = useState(() => initialPage(report, searchParams.get("sheet")));
  const [findingId, setFindingId] = useState<string | null>(() =>
    initialFinding(report, searchParams.get("finding")),
  );

  useEffect(() => {
    syncUrl(page, findingId);
  }, [page, findingId]);

  const jump = useCallback((pageIndex: number, id: string | null) => {
    setPage(pageIndex);
    setFindingId(id);
    document.querySelector("[data-sheet-stage]")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, []);

  const stats = report.stats ?? summariseStats(report);
  const title = report.input.address ?? report.input.apn ?? report.input.filename;
  const feasibility = report.feasibility;

  return (
    <article className="space-y-6" data-plancheck-report={report.job_id}>
      <DisclaimerBanner text={report.disclaimer} />

      <header className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
            Plan pre-check
          </p>
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">{title}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            <span className="font-mono">{report.input.filename}</span> ·{" "}
            {formatBytes(report.input.size_bytes)} · {report.source.page_count} page
            {report.source.page_count === 1 ? "" : "s"}
            {report.input.project_type && ` · ${PROJECT_TYPE_LABELS[report.input.project_type]}`}
            {feasibility?.parcel?.apn && (
              <>
                {" "}
                · APN <span className="font-mono">{feasibility.parcel.apn}</span>
              </>
            )}
            {feasibility?.zoning?.zone_string && (
              <>
                {" "}
                · zone <span className="font-mono">{feasibility.zoning.zone_string}</span>
              </>
            )}
          </p>
          <div className="mt-2 flex flex-wrap gap-1.5" data-stats>
            {(Object.keys(stats.findings) as FindingStatus[]).map((s) => (
              <Badge key={s} variant="outline" className={statusClass(s)}>
                {stats.findings[s]} {findingStatusLabel(s).toLowerCase()}
              </Badge>
            ))}
            <Badge variant="outline">
              {stats.facts.ok} facts read · {stats.facts.needs_info} needs info
            </Badge>
          </div>
        </div>
        <PlanCheckActions report={report} />
      </header>

      {report.warnings.length > 0 && (
        <Alert>
          <AlertTriangle aria-hidden="true" />
          <AlertTitle>Warnings</AlertTitle>
          <AlertDescription>
            <ul className="list-disc pl-5">
              {report.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}

      <section className="grid gap-6 xl:grid-cols-5 [&>*]:min-w-0">
        <div className="xl:col-span-3">
          <SheetViewer
            report={report}
            page={page}
            onPageChange={(p) => setPage(p)}
            selectedFindingId={findingId}
            onSelectFinding={setFindingId}
          />
        </div>
        <div className="xl:col-span-2">
          <FindingsPanel
            findings={report.findings}
            facts={report.facts}
            markups={report.markups}
            selectedFindingId={findingId}
            onSelect={setFindingId}
            onJump={jump}
          />
        </div>
      </section>

      <FactsPanel facts={report.facts} onJump={(p) => jump(p, null)} />
      <CommonlyCitedPanel corrections={report.commonly_cited} />
      {report.summary && <SummaryCard summary={report.summary} />}

      {feasibility && (
        <details className="group rounded-xl border bg-card" data-site-feasibility>
          <summary className="flex cursor-pointer list-none items-center justify-between gap-2 px-6 py-4 font-semibold">
            <span>
              Site feasibility
              <span className="ml-2 text-sm font-normal text-muted-foreground">
                parcel, zoning envelope, flags, SB 9 and ADU notes for this site
              </span>
            </span>
            <ChevronDown
              className="size-4 transition-transform group-open:rotate-180"
              aria-hidden="true"
            />
          </summary>
          <div className="border-t px-6 py-6">
            <ReportView report={feasibility} />
          </div>
        </details>
      )}

      <section className="rounded-lg border bg-muted/30 p-4 text-xs text-muted-foreground">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium text-foreground">Extraction</span>
          <Badge variant="outline">{report.extraction.backend}</Badge>
          {report.extraction.vision_model && (
            <Badge variant="outline">{report.extraction.vision_model}</Badge>
          )}
          <span>pipeline {report.extraction.pipeline_version}</span>
          <span>
            thresholds{" "}
            <span className="font-mono">
              {Object.entries(report.extraction.confidence_thresholds)
                .map(([k, v]) => `${k}=${v}`)
                .join(" ")}
            </span>
          </span>
          {(report.usage.input_tokens > 0 || report.usage.output_tokens > 0) && (
            <span>
              model usage {report.usage.input_tokens.toLocaleString("en-US")} in /{" "}
              {report.usage.output_tokens.toLocaleString("en-US")} out tokens
              {report.usage.cost_usd > 0 && ` · $${report.usage.cost_usd.toFixed(4)}`}
            </span>
          )}
        </div>
        {report.extraction.warnings.length > 0 && (
          <ul className="mt-2 list-disc pl-5">
            {report.extraction.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        )}
        <p className="mt-2 font-mono">
          job {report.job_id} · schema {report.schema_version} · generated{" "}
          {formatDateTime(report.generated_at)} · sha256 {report.source.sha256.slice(0, 12)}…
        </p>
      </section>

      <DisclaimerBanner text={report.disclaimer} />
    </article>
  );
}
