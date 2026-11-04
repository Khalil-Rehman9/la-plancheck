"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ArrowLeft, FileDown, Printer } from "lucide-react";
import Markdown from "react-markdown";

import { CitationChip } from "@/components/report/CitationChip";
import { DisclaimerBanner } from "@/components/report/DisclaimerBanner";
import { EnvelopeRows } from "@/components/report/EnvelopeTable";
import { ReportError } from "@/components/report/ReportError";
import { ReportSkeleton } from "@/components/report/ReportSkeleton";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { requestFromParams } from "@/app/report/ReportPageClient";
import {
  absoluteApiUrl,
  feasibilityPdfUrl,
  fetchFeasibility,
  type FeasibilityReport,
  type FeasibilityRequest,
} from "@/lib/api";
import { limitText, measuredText, sortFindings } from "@/lib/findings";
import { findingStatusLabel } from "@/lib/plancheck";
import {
  formatDateTime,
  formatFeet,
  formatSqft,
  groupEnvelope,
  groupFlags,
  sb9Label,
  statusLabel,
} from "@/lib/zoning";

type State =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "error"; error: unknown }
  | { status: "ready"; report: FeasibilityReport };

/** `/report/print?address=|apn=`: print-optimised feasibility report (tables only, no map). */
export function PrintReportClient() {
  const searchParams = useSearchParams();
  const request = requestFromParams(searchParams);
  const requestKey = JSON.stringify(request);
  const [state, setState] = useState<State>({ status: request ? "loading" : "idle" });

  // Hide the site header / footer chrome on screen as well as in print.
  useEffect(() => {
    document.body.classList.add("print-view");
    return () => document.body.classList.remove("print-view");
  }, []);

  useEffect(() => {
    const req = JSON.parse(requestKey) as FeasibilityRequest | null;
    if (!req) {
      setState({ status: "idle" });
      return;
    }
    const controller = new AbortController();
    setState({ status: "loading" });
    fetchFeasibility(req, { signal: controller.signal })
      .then((report) => setState({ status: "ready", report }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setState({ status: "error", error });
      });
    return () => controller.abort();
  }, [requestKey]);

  if (state.status === "idle") {
    return (
      <ReportError
        error={new Error("Add ?address=... or ?apn=... to the URL to print a feasibility report.")}
      />
    );
  }
  if (state.status === "loading") return <ReportSkeleton />;
  if (state.status === "error") return <ReportError error={state.error} />;
  return <PrintReportView report={state.report} request={request ?? {}} />;
}

/** The printable layout. Disclaimer at the top and the bottom; page breaks before each table. */
export function PrintReportView({
  report,
  request,
}: {
  report: FeasibilityReport;
  request: Pick<FeasibilityRequest, "address" | "apn">;
}) {
  const title =
    report.parcel.situs_address ??
    report.location.matched_address ??
    report.input.address ??
    report.parcel.apn;
  const flags = groupFlags(report.flags);
  const envelope = groupEnvelope(report.envelope.items);
  const backHref = request.apn
    ? `/report?apn=${encodeURIComponent(request.apn)}`
    : `/report?address=${encodeURIComponent(request.address ?? "")}`;
  const serverPdf = absoluteApiUrl(feasibilityPdfUrl(request));

  return (
    <article className="print-report space-y-6" data-print-report={report.report_id}>
      <div className="print-hidden flex flex-wrap items-center gap-2">
        <Button variant="ghost" size="sm" asChild>
          <Link href={backHref}>
            <ArrowLeft aria-hidden="true" />
            Back to the report
          </Link>
        </Button>
        <Button type="button" variant="outline" size="sm" onClick={() => window.print()}>
          <Printer aria-hidden="true" />
          Print
        </Button>
        <Button variant="outline" size="sm" asChild>
          <a href={serverPdf} data-server-pdf>
            <FileDown aria-hidden="true" />
            Server PDF
          </a>
        </Button>
        <span className="text-xs text-muted-foreground">
          Same content as the API&apos;s PDF: the disclaimer is printed on every page.
        </span>
      </div>

      <DisclaimerBanner text={report.disclaimer} />

      <header>
        <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          Feasibility pre-check · LA PlanCheck
        </p>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          APN <span className="font-mono">{report.parcel.apn}</span> · zone{" "}
          <span className="font-mono">{report.zoning.zone_string}</span> · generated{" "}
          {formatDateTime(report.generated_at)} · report{" "}
          <span className="font-mono">{report.report_id}</span>
        </p>
      </header>

      {report.warnings.length > 0 && (
        <section className="print-avoid-break">
          <h2 className="text-base font-semibold">Warnings</h2>
          <ul className="mt-1 list-disc pl-5 text-sm">
            {report.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </section>
      )}

      <section className="print-avoid-break">
        <h2 className="text-base font-semibold">Parcel and zoning</h2>
        <Table>
          <TableBody>
            <Row label="Situs address" value={report.parcel.situs_address ?? "—"} />
            <Row label="APN / AIN" value={`${report.parcel.apn}${report.parcel.ain ? ` / ${report.parcel.ain}` : ""}`} />
            <Row label="Use" value={report.parcel.use_description ?? report.parcel.use_type ?? "—"} />
            <Row
              label="Lot area"
              value={`${formatSqft(report.parcel.lot_area_sqft)} (${report.parcel.lot_area_source})`}
            />
            <Row
              label="Lot width x depth"
              value={`${formatFeet(report.parcel.lot_width_ft)} x ${formatFeet(report.parcel.lot_depth_ft)}${
                report.parcel.dimensions_source ? " (approximate)" : ""
              }`}
            />
            <Row label="Zone" value={report.zoning.zone_string} />
            <Row label="Zone class / family" value={`${report.zoning.zone_class} / ${report.zoning.zone_family}`} />
            <Row label="Height district" value={report.zoning.height_district ?? "—"} />
            <Row label="Qualifiers" value={report.zoning.qualifiers.join(", ") || "—"} />
            <Row label="Overlays" value={report.zoning.overlays.join(", ") || "—"} />
            {report.zoning.split_zoning && (
              <Row
                label="Split zoning"
                value={report.zoning.zones
                  .map((z) => `${z.zone_string} (${Math.round(z.area_fraction * 100)}%)`)
                  .join(", ")}
              />
            )}
            <Row label="Geocoder" value={`${report.location.geocoder} · ${report.location.matched_address ?? ""}`} />
          </TableBody>
        </Table>
      </section>

      <section className="print-break-before">
        <h2 className="text-base font-semibold">Zoning envelope</h2>
        <p className="text-xs text-muted-foreground">
          Rule pack {report.envelope.rules_pack} v{report.envelope.rules_version}, effective{" "}
          {report.envelope.effective_date}.
        </p>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-[32%]">Standard</TableHead>
              <TableHead>Value</TableHead>
              <TableHead className="w-[22%]">Citation</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {envelope.map((group) => (
              <GroupRows key={group.category} category={group.category}>
                <EnvelopeRows items={group.items} />
              </GroupRows>
            ))}
          </TableBody>
        </Table>
      </section>

      {report.findings.length > 0 && (
        <section className="print-break-before">
          <h2 className="text-base font-semibold">Findings</h2>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-[12%]">Status</TableHead>
                <TableHead>Rule</TableHead>
                <TableHead className="w-[13%]">Measured</TableHead>
                <TableHead className="w-[13%]">Limit</TableHead>
                <TableHead className="w-[18%]">Citation</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sortFindings(report.findings).map((f) => (
                <TableRow key={f.finding_id} data-finding-row={f.finding_id} data-status={f.status}>
                  <TableCell className="align-top">{findingStatusLabel(f.status)}</TableCell>
                  <TableCell className="align-top whitespace-normal">
                    <div className="font-medium">{f.title}</div>
                    <div className="text-xs text-muted-foreground">{f.message}</div>
                  </TableCell>
                  <TableCell className="align-top font-mono">{measuredText(f)}</TableCell>
                  <TableCell className="align-top font-mono">{limitText(f)}</TableCell>
                  <TableCell className="align-top">
                    <CitationChip citation={f.citation} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </section>
      )}

      <section className="print-break-before">
        <h2 className="text-base font-semibold">Flags</h2>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-[22%]">Flag</TableHead>
              <TableHead className="w-[14%]">Status</TableHead>
              <TableHead>What it changes</TableHead>
              <TableHead className="w-[18%]">Citation</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {[...flags.yes, ...flags.unknown, ...flags.no].map((f) => (
              <TableRow key={f.key}>
                <TableCell className="align-top font-medium">{f.label}</TableCell>
                <TableCell className="align-top">
                  {statusLabel(f.status)} ({f.severity})
                </TableCell>
                <TableCell className="align-top whitespace-normal text-xs">
                  {f.explanation} {f.impact}
                </TableCell>
                <TableCell className="align-top">
                  {f.citation ? <CitationChip citation={f.citation} /> : "—"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </section>

      <section>
        <h2 className="text-base font-semibold">SB 9 and ADU</h2>
        <Table>
          <TableBody>
            <Row label="SB 9" value={sb9Label(report.sb9.eligibility)} />
            {report.sb9.reasons.map((r) => (
              <Row key={r} label="" value={r} />
            ))}
            <Row label="ADU allowed" value={report.adu.allowed ? "yes, per state standards" : "no"} />
            {report.adu.items.length > 0 && (
              <TableRow>
                <TableCell colSpan={2} className="p-0">
                  <Table>
                    <TableBody>
                      <EnvelopeRows items={report.adu.items} />
                    </TableBody>
                  </Table>
                </TableCell>
              </TableRow>
            )}
            {report.adu.notes.map((n) => (
              <Row key={n} label="" value={n} />
            ))}
          </TableBody>
        </Table>
      </section>

      {report.summary && (
        <section className="print-break-before">
          <h2 className="text-base font-semibold">
            Summary{" "}
            <span className="text-xs font-normal text-muted-foreground">
              ({report.summary.generated_by === "claude_agent_sdk" ? `Claude · ${report.summary.model ?? "model"}` : "template"}
              ; it explains, it does not decide)
            </span>
          </h2>
          <div className="report-markdown">
            <Markdown>{report.summary.text}</Markdown>
          </div>
        </section>
      )}

      <section className="text-xs text-muted-foreground">
        Data mode {report.data.mode}
        {Object.keys(report.data.vintage).length > 0 &&
          ` · vintage ${Object.entries(report.data.vintage)
            .map(([k, v]) => `${k}: ${v ?? "unknown"}`)
            .join(", ")}`}{" "}
        · schema {report.schema_version}
      </section>

      <DisclaimerBanner text={report.disclaimer} />
    </article>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <TableRow>
      <TableCell className="w-[35%] align-top font-medium">{label}</TableCell>
      <TableCell className="align-top whitespace-normal">{value}</TableCell>
    </TableRow>
  );
}

function GroupRows({ category, children }: { category: string; children: React.ReactNode }) {
  return (
    <>
      <TableRow className="bg-muted/50">
        <TableCell colSpan={3} className="py-1.5 text-xs font-semibold tracking-wide uppercase">
          {category}
        </TableCell>
      </TableRow>
      {children}
    </>
  );
}
