"use client";

import Link from "next/link";
import { Braces, FileDown, FileText, Printer } from "lucide-react";

import { Button } from "@/components/ui/button";
import { absoluteApiUrl, feasibilityPdfUrl, type FeasibilityReport } from "@/lib/api";
import { reportFilename } from "@/lib/zoning";

/** Download the raw report JSON as a file. */
export function downloadJson(report: FeasibilityReport): void {
  const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = reportFilename(report);
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

/** `/report/print?apn=|address=` for the report's input (APN preferred when the input had one). */
export function printViewHref(report: Pick<FeasibilityReport, "input" | "parcel">): string {
  const params = new URLSearchParams(
    report.input.apn
      ? { apn: report.input.apn }
      : report.input.address
        ? { address: report.input.address }
        : { apn: report.parcel.apn },
  );
  return `/report/print?${params.toString()}`;
}

/** PDF, print view, JSON and print. */
export function ReportActions({ report }: { report: FeasibilityReport }) {
  const pdfHref = absoluteApiUrl(
    feasibilityPdfUrl(
      report.input.apn
        ? { apn: report.input.apn }
        : report.input.address
          ? { address: report.input.address }
          : { apn: report.parcel.apn },
    ),
  );
  return (
    <div className="print-hidden flex flex-wrap items-center gap-2">
      <Button size="sm" asChild>
        <a href={pdfHref} download={reportFilename(report).replace(/\.json$/, ".pdf")} data-download="feasibility.pdf">
          <FileDown aria-hidden="true" />
          PDF report
        </a>
      </Button>
      <Button variant="outline" size="sm" asChild>
        <Link href={printViewHref(report)} data-print-view>
          <FileText aria-hidden="true" />
          Print view
        </Link>
      </Button>
      <Button type="button" variant="outline" size="sm" onClick={() => downloadJson(report)}>
        <Braces aria-hidden="true" />
        JSON
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        onClick={() => window.print()}
        aria-label="Print"
        title="Print"
      >
        <Printer aria-hidden="true" />
      </Button>
    </div>
  );
}
