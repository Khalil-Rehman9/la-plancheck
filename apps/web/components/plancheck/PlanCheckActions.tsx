"use client";

import { Download, FileJson, Printer } from "lucide-react";

import { Button } from "@/components/ui/button";
import { absoluteApiUrl, jobReportJsonUrl, jobReportPdfUrl } from "@/lib/api";
import type { PlanCheckReport } from "@/lib/plancheck";

/**
 * "Download report.pdf", "Download report.json" and "Print".
 *
 * The downloads are plain links to the API (`links.pdf` / `links.json`, falling back to the URL
 * builders), made absolute with `absoluteApiUrl`. In Clerk auth mode the browser cannot attach a
 * bearer header to a navigation, so these links work only when the API accepts the session
 * cookie or when auth is off; see README.
 */
export function PlanCheckActions({ report }: { report: Pick<PlanCheckReport, "job_id" | "links"> }) {
  const pdfHref = absoluteApiUrl(report.links?.pdf ?? jobReportPdfUrl(report.job_id));
  const jsonHref = absoluteApiUrl(report.links?.json ?? jobReportJsonUrl(report.job_id));
  return (
    <div className="print-hidden flex flex-wrap gap-2">
      <Button variant="outline" size="sm" asChild>
        <a href={pdfHref} download={`la-plancheck-${report.job_id}.pdf`} data-download="report.pdf">
          <Download aria-hidden="true" />
          Download report.pdf
        </a>
      </Button>
      <Button variant="outline" size="sm" asChild>
        <a href={jsonHref} download={`la-plancheck-${report.job_id}.json`} data-download="report.json">
          <FileJson aria-hidden="true" />
          Download report.json
        </a>
      </Button>
      <Button type="button" variant="outline" size="sm" onClick={() => window.print()}>
        <Printer aria-hidden="true" />
        Print
      </Button>
    </div>
  );
}
