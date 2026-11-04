import type { Metadata } from "next";

import { DatasetsClient } from "./DatasetsClient";

export const metadata: Metadata = {
  title: "Datasets",
};

/** `/datasets`: the dataset catalogue served by `GET /datasets`. */
export default function DatasetsPage() {
  return (
    <div className="mx-auto max-w-6xl px-4 py-6 sm:py-8">
      <header className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">Datasets</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Public GIS layers the pre-check reads, as listed in the API catalogue. Each overlay or
          hazard layer drives exactly one report flag.
        </p>
      </header>
      <DatasetsClient />
    </div>
  );
}
