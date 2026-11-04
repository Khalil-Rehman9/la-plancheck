"use client";

import Link from "next/link";
import { Download, FileText, Printer } from "lucide-react";

import { Button } from "@/components/ui/button";
import type { FeasibilityReport } from "@/lib/api";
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

/** "Download JSON", "Print view" and "Print" buttons. */
export function ReportActions({ report }: { report: FeasibilityReport }) {
  return (
    <div className="print-hidden flex flex-wrap gap-2">
      <Button type="button" variant="outline" size="sm" onClick={() => downloadJson(report)}>
        <Download aria-hidden="true" />
        Download JSON
      </Button>
      <Button variant="outline" size="sm" asChild>
        <Link href={printViewHref(report)} data-print-view>
          <FileText aria-hidden="true" />
          Print view
        </Link>
      </Button>
      <Button type="button" variant="outline" size="sm" onClick={() => window.print()}>
        <Printer aria-hidden="true" />
        Print
      </Button>
    </div>
  );
}
