import type { Metadata } from "next";
import { Suspense } from "react";

import { ReportSkeleton } from "@/components/report/ReportSkeleton";
import { PrintReportClient } from "./PrintReportClient";

export const metadata: Metadata = {
  title: "Print report",
};

/** `/report/print?address=...` or `?apn=...`: print-optimised feasibility view. Pre-check, not approval. */
export default function PrintReportPage() {
  return (
    <div className="mx-auto max-w-4xl px-4 py-6 print:max-w-none print:px-0 print:py-0">
      <Suspense fallback={<ReportSkeleton />}>
        <PrintReportClient />
      </Suspense>
    </div>
  );
}
