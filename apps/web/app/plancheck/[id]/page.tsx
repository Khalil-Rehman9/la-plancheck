import type { Metadata } from "next";
import { Suspense } from "react";

import { ReportSkeleton } from "@/components/report/ReportSkeleton";
import { PlanCheckJobClient } from "./PlanCheckJobClient";

export const metadata: Metadata = {
  title: "Plan check",
};

/** `/plancheck/{job_id}`: polls the job and renders the plan-check report. Pre-check, not approval. */
export default function PlanCheckJobPage() {
  return (
    <div className="mx-auto max-w-[1600px] px-4 py-6 sm:px-6 sm:py-8">
      <Suspense fallback={<ReportSkeleton />}>
        <PlanCheckJobClient />
      </Suspense>
    </div>
  );
}
