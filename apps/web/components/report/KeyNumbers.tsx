import type { FeasibilityReport } from "@/lib/api";
import { keyNumbers } from "@/lib/report-summary";
import { cn } from "@/lib/utils";
import { CitationChip } from "./CitationChip";

/** The headline numbers of the envelope in one strip: lot, height, floor area, setbacks, parking, ADU. */
export function KeyNumbers({ report }: { report: Pick<FeasibilityReport, "envelope" | "parcel"> }) {
  const tiles = keyNumbers(report);
  if (tiles.length === 0) return null;
  return (
    <dl
      data-key-numbers={tiles.length}
      className={cn(
        "grid grid-cols-2 overflow-hidden rounded-xl border bg-card sm:grid-cols-3",
        tiles.length >= 6 ? "lg:grid-cols-6" : tiles.length === 5 ? "lg:grid-cols-5" : "lg:grid-cols-4",
      )}
    >
      {tiles.map((tile) => (
        <div
          key={tile.key}
          className="flex min-w-0 flex-col gap-1 border-b border-r px-4 py-3.5 last:border-r-0 sm:[&:nth-child(3n)]:border-r-0 lg:border-b-0 lg:[&:nth-child(3n)]:border-r lg:last:border-r-0"
        >
          <dt className="text-xs font-medium text-muted-foreground">{tile.label}</dt>
          <dd className="tnum truncate text-[22px] font-semibold leading-7 tracking-tight" title={tile.value}>
            {tile.value}
          </dd>
          <dd className="line-clamp-2 min-h-4 text-xs leading-4 text-muted-foreground">
            {tile.detail ?? ""}
          </dd>
          {tile.citation && (
            <dd className="mt-auto flex items-center gap-1.5 pt-1">
              <CitationChip citation={tile.citation} className="text-[11px]" />
              {tile.unverified && (
                <span
                  className="size-1.5 shrink-0 rounded-full bg-warn"
                  title="Value awaiting verification against the current LAMC text"
                  aria-label="awaiting verification"
                />
              )}
            </dd>
          )}
        </div>
      ))}
    </dl>
  );
}
