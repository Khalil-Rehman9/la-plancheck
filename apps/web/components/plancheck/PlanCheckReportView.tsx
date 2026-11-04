"use client";

import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ChevronDown } from "lucide-react";
import Markdown from "react-markdown";

import { DisclaimerBanner, NoticeBar } from "@/components/report/DisclaimerBanner";
import { ReportView, ZoneChips } from "@/components/report/ReportView";
import { SectionHeading } from "@/components/report/SectionHeading";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { pageWithMostMarkups } from "@/lib/markups";
import { formatBytes, PROJECT_TYPE_LABELS, type PlanCheckReport } from "@/lib/plancheck";
import { formatDateTime } from "@/lib/zoning";
import { CommonlyCitedPanel } from "./CommonlyCitedPanel";
import { ComplianceSummary } from "./ComplianceSummary";
import { FactsPanel } from "./FactsPanel";
import { FindingsPanel } from "./FindingsPanel";
import { PlanCheckActions } from "./PlanCheckActions";

/** PDF.js needs the DOM; the viewer is rendered on the client only. */
const SheetViewer = dynamic(() => import("./SheetViewer"), {
  ssr: false,
  loading: () => <Skeleton className="h-full min-h-[420px] w-full rounded-none" aria-label="Loading the sheet viewer" />,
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

/** The full plan-check report: summary, workspace (sheets + inspector), context sections. */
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
    document.querySelector("[data-workspace]")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, []);

  const title = report.input.address ?? report.input.apn ?? report.input.filename;
  const feasibility = report.feasibility;
  const sheetCount = report.sheets.length;
  const notes = Array.from(new Set([...report.warnings, ...report.extraction.warnings]));

  return (
    <article className="space-y-8" data-plancheck-report={report.job_id}>
      <NoticeBar text={report.disclaimer} />

      <header className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
        <div className="min-w-0">
          <p className="tnum text-xs font-medium tracking-wider text-muted-foreground uppercase">
            Plan pre-check · {report.input.filename} · {sheetCount} sheet{sheetCount === 1 ? "" : "s"}
            {report.input.project_type && ` · ${PROJECT_TYPE_LABELS[report.input.project_type]}`}
          </p>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight sm:text-[28px] sm:leading-9">{title}</h1>
          <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm">
            {feasibility?.zoning && <ZoneChips zoning={feasibility.zoning} />}
            {feasibility?.zoning?.zone_description && (
              <span className="text-muted-foreground">{feasibility.zoning.zone_description}</span>
            )}
            {feasibility?.parcel?.apn && (
              <span className="tnum text-muted-foreground">APN {feasibility.parcel.apn}</span>
            )}
          </div>
        </div>
        <PlanCheckActions report={report} />
      </header>

      <ComplianceSummary report={report} onJump={jump} />

      <section
        data-workspace
        aria-label="Drawings and findings"
        className="overflow-hidden rounded-xl border bg-card"
      >
        <div className="grid grid-cols-1 lg:h-[calc(100vh-11rem)] lg:min-h-[640px] lg:grid-cols-[minmax(0,1fr)_400px] xl:grid-cols-[minmax(0,1fr)_440px]">
          <SheetViewer
            report={report}
            page={page}
            onPageChange={(p) => setPage(p)}
            selectedFindingId={findingId}
            onSelectFinding={setFindingId}
            className="h-[70vh] min-h-[420px] border-b lg:h-auto lg:border-r lg:border-b-0"
          />
          <Tabs defaultValue="findings" className="flex min-h-0 flex-col gap-0 max-lg:h-[70vh]">
            <TabsList variant="line" className="h-11 w-full shrink-0 justify-start gap-0 rounded-none border-b px-2">
              <TabsTrigger value="findings" className="h-full flex-none px-3 text-sm" data-inspector-tab="findings">
                Findings
                <span className="tnum ml-1 rounded-full bg-muted px-1.5 text-[11px] text-muted-foreground">
                  {report.findings.length}
                </span>
              </TabsTrigger>
              <TabsTrigger value="facts" className="h-full flex-none px-3 text-sm" data-inspector-tab="facts">
                Facts
                <span className="tnum ml-1 rounded-full bg-muted px-1.5 text-[11px] text-muted-foreground">
                  {report.facts.length}
                </span>
              </TabsTrigger>
              {report.summary && (
                <TabsTrigger value="summary" className="h-full flex-none px-3 text-sm" data-inspector-tab="summary">
                  Summary
                </TabsTrigger>
              )}
            </TabsList>
            <TabsContent value="findings" className="flex min-h-0 flex-1 flex-col">
              <FindingsPanel
                findings={report.findings}
                facts={report.facts}
                markups={report.markups}
                selectedFindingId={findingId}
                onSelect={setFindingId}
                onJump={jump}
                className="min-h-0 flex-1"
              />
            </TabsContent>
            <TabsContent value="facts" className="flex min-h-0 flex-1 flex-col">
              <FactsPanel facts={report.facts} onJump={(p) => jump(p, null)} className="min-h-0 flex-1" />
            </TabsContent>
            {report.summary && (
              <TabsContent value="summary" className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-5 py-4">
                <p className="mb-3 text-xs text-muted-foreground">
                  {report.summary.generated_by === "claude_agent_sdk"
                    ? `Written by Claude${report.summary.model ? ` (${report.summary.model})` : ""} from the findings. It explains; the rules decide.`
                    : "Template summary written from the findings. Set an Anthropic API key for a written one."}
                </p>
                <div className="report-markdown text-sm leading-6">
                  <Markdown>{report.summary.text}</Markdown>
                </div>
              </TabsContent>
            )}
          </Tabs>
        </div>
      </section>

      <CommonlyCitedPanel corrections={report.commonly_cited} />

      {feasibility && (
        <details className="group rounded-xl border bg-card" data-site-feasibility>
          <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-5 py-4 [&::-webkit-details-marker]:hidden">
            <span>
              <span className="text-[17px] font-semibold tracking-tight">Site feasibility</span>
              <span className="mt-0.5 block text-sm text-muted-foreground">
                Parcel, zoning envelope, overlays, SB 9 and ADU notes for this site
              </span>
            </span>
            <ChevronDown className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180" aria-hidden="true" />
          </summary>
          <div className="border-t px-5 py-6">
            <ReportView report={feasibility} embedded />
          </div>
        </details>
      )}

      <section id="about-check" className="scroll-mt-20" data-plancheck-about>
        <SectionHeading title="About this check" />
        <div className="rounded-xl border bg-card px-5 py-4 text-sm">
          <dl className="grid gap-x-8 gap-y-2 sm:grid-cols-[max-content_1fr]">
            <dt className="text-muted-foreground">Drawing set</dt>
            <dd className="font-medium">
              {report.input.filename} · {formatBytes(report.input.size_bytes)} · {report.source.page_count} page
              {report.source.page_count === 1 ? "" : "s"} ({report.source.format.toUpperCase()})
            </dd>
            <dt className="text-muted-foreground">Facts read by</dt>
            <dd className="font-medium">
              {report.extraction.backend === "deterministic"
                ? "Text-layer heuristics (no vision model)"
                : `${report.extraction.backend}${report.extraction.vision_model ? ` · ${report.extraction.vision_model}` : ""}`}
            </dd>
            {(report.usage.input_tokens > 0 || report.usage.output_tokens > 0) && (
              <>
                <dt className="text-muted-foreground">Model usage</dt>
                <dd className="tnum font-medium">
                  {report.usage.input_tokens.toLocaleString("en-US")} in · {report.usage.output_tokens.toLocaleString("en-US")} out tokens
                  {report.usage.cost_usd > 0 && ` · $${report.usage.cost_usd.toFixed(4)}`}
                </dd>
              </>
            )}
            <dt className="text-muted-foreground">Generated</dt>
            <dd className="font-medium">{formatDateTime(report.generated_at)}</dd>
            <dt className="text-muted-foreground">Job ID</dt>
            <dd className="font-mono text-xs leading-5 break-all">
              {report.job_id}{" "}
              <span className="text-muted-foreground">
                · pipeline {report.extraction.pipeline_version} · sha256 {report.source.sha256.slice(0, 12)}…
              </span>
            </dd>
          </dl>
          {notes.length > 0 && (
            <div className="mt-4 border-t pt-4">
              <h3 className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                Notes on this check
              </h3>
              <ul className="mt-2 space-y-1.5 text-sm leading-6 text-muted-foreground">
                {notes.map((w) => (
                  <li key={w} className="flex gap-2">
                    <span className="mt-[11px] size-1 shrink-0 rounded-full bg-muted-foreground/60" aria-hidden="true" />
                    <span>{w}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </section>

      <DisclaimerBanner text={report.disclaimer} />
    </article>
  );
}
