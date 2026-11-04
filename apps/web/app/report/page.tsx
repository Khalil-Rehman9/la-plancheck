import type { Metadata } from "next";
import { Suspense } from "react";

import { ReportSkeleton } from "@/components/report/ReportSkeleton";
import { ReportPageClient } from "./ReportPageClient";

export const metadata: Metadata = {
  title: "Report",
};

/** `/report?address=...` or `/report?apn=...`. The client part reads the query string. */
export default function ReportPage() {
  return (
    <div className="mx-auto max-w-[1400px] px-4 py-6 sm:px-6 sm:py-8">
      <Suspense fallback={<ReportSkeleton />}>
        <ReportPageClient />
      </Suspense>
    </div>
  );
}
