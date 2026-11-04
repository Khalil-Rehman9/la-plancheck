"use client";

import { formatFactValue, type FactMethod, type ProposalFact } from "@/lib/plancheck";
import { cn } from "@/lib/utils";

const METHOD_LABELS: Record<FactMethod, string> = {
  text_table: "from a text table",
  dimension_string: "from a dimension string",
  vision: "read by the vision model",
  computed: "computed",
  manual: "entered by hand",
};

interface FactsPanelProps {
  facts: ProposalFact[];
  /** Jump the viewer to a sheet (no finding selected). */
  onJump?: (pageIndex: number) => void;
  className?: string;
}

/** Thin confidence bar: red below 0.6, amber below 0.8, green above. */
export function ConfidenceBar({ value }: { value: number }) {
  const pct = Math.max(0, Math.min(100, Math.round(value * 100)));
  const tone = value < 0.6 ? "bg-fail" : value < 0.8 ? "bg-warn" : "bg-pass";
  return (
    <span className="inline-flex items-center gap-1.5" title={`confidence ${value.toFixed(2)}`}>
      <span
        className="h-1 w-12 overflow-hidden rounded-full bg-muted"
        role="meter"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        aria-label="extraction confidence"
      >
        <span className={cn("block h-full rounded-full", tone)} style={{ width: `${pct}%` }} />
      </span>
      <span className="tnum text-[11px] text-muted-foreground">{pct}%</span>
    </span>
  );
}

/** Facts read from the drawings: value, how and where it was read, confidence. needs_info is never guessed. */
export function FactsPanel({ facts, onJump, className }: FactsPanelProps) {
  const needsInfo = facts.filter((f) => f.status === "needs_info").length;
  return (
    <div className={cn("flex min-h-0 flex-col", className)} data-facts-panel={facts.length}>
      <p className="shrink-0 border-b px-3 py-2 text-xs text-muted-foreground">
        <span className="tnum font-medium text-foreground">{facts.length}</span> facts read
        {needsInfo > 0 && (
          <>
            {" "}
            · <span className="tnum font-medium text-warn">{needsInfo}</span> below the confidence
            threshold, left as needs info
          </>
        )}
        . Lot area, width and depth come from the Assessor parcel, not the drawings.
      </p>
      {facts.length === 0 ? (
        <p className="p-4 text-sm text-muted-foreground">No facts were read from this set.</p>
      ) : (
        <ul className="scrollbar-thin min-h-0 flex-1 divide-y overflow-y-auto">
          {facts.map((fact) => {
            const pages = Array.from(new Map(fact.sources.map((s) => [s.page_index, s])).values());
            const needs = fact.status === "needs_info";
            return (
              <li key={fact.key} className="px-3 py-2.5" data-fact-row={fact.key} data-status={fact.status}>
                <div className="flex items-baseline justify-between gap-3">
                  <span className="min-w-0 truncate text-sm font-medium">{fact.label}</span>
                  {needs ? (
                    <span className="shrink-0 rounded bg-warn-soft px-1.5 py-px text-[11px] font-semibold tracking-wide text-warn uppercase">
                      Needs info
                    </span>
                  ) : (
                    <span className="tnum shrink-0 text-sm font-semibold">
                      {formatFactValue(fact.value, fact.unit)}
                    </span>
                  )}
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
                  <ConfidenceBar value={fact.confidence} />
                  <span>{METHOD_LABELS[fact.method] ?? fact.method}</span>
                  {pages.map((s) => (
                    <button
                      key={s.page_index}
                      type="button"
                      className="tnum rounded border bg-card px-1 py-px font-medium hover:border-foreground/30 hover:text-foreground"
                      onClick={() => onJump?.(s.page_index)}
                      title={s.raw_text ? `"${s.raw_text}"` : undefined}
                    >
                      {s.sheet_number ?? `p.${s.page_index + 1}`}
                    </button>
                  ))}
                </div>
                {(needs || fact.note) && (
                  <p className="mt-1 text-xs leading-5 text-muted-foreground">
                    {fact.note ?? "Not found, or below the confidence threshold; nothing was guessed."}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
