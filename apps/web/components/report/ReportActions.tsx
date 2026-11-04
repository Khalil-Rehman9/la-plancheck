"use client";

import { Download, Printer } from "lucide-react";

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

/** "Download JSON" and "Print" buttons. */
export function ReportActions({ report }: { report: FeasibilityReport }) {
  return (
    <div className="print-hidden flex flex-wrap gap-2">
      <Button type="button" variant="outline" size="sm" onClick={() => downloadJson(report)}>
        <Download aria-hidden="true" />
        Download JSON
      </Button>
      <Button type="button" variant="outline" size="sm" onClick={() => window.print()}>
        <Printer aria-hidden="true" />
        Print
      </Button>
    </div>
  );
}
