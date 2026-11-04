import type { Metadata } from "next";
import { Suspense } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { PlanCheckUploadClient } from "./PlanCheckUploadClient";

export const metadata: Metadata = {
  title: "Plan check",
  description:
    "Upload a residential drawing set (PDF or DXF) for a zoning pre-check against the LAMC. Not a permit approval.",
};

/** `/plancheck`: upload a drawing set and start a plan-check job. */
export default function PlanCheckPage() {
  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6 sm:py-10">
      <Suspense fallback={<Skeleton className="h-96 w-full" />}>
        <PlanCheckUploadClient />
      </Suspense>
    </div>
  );
}
