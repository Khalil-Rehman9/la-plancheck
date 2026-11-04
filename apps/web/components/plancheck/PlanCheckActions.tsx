"use client";

import { Braces, FileDown, Printer } from "lucide-react";

import { Button } from "@/components/ui/button";
import { absoluteApiUrl, jobReportJsonUrl, jobReportPdfUrl } from "@/lib/api";
import type { PlanCheckReport } from "@/lib/plancheck";

/**
 * "PDF report", "JSON" and print.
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
    <div className="print-hidden flex flex-wrap items-center gap-2">
      <Button size="sm" asChild>
        <a href={pdfHref} download={`la-plancheck-${report.job_id}.pdf`} data-download="report.pdf">
          <FileDown aria-hidden="true" />
          PDF report
        </a>
      </Button>
      <Button variant="outline" size="sm" asChild>
        <a href={jsonHref} download={`la-plancheck-${report.job_id}.json`} data-download="report.json">
          <Braces aria-hidden="true" />
          JSON
        </a>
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
