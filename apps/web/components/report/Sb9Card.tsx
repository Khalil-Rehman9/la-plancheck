import type { ReportSb9, Sb9Eligibility } from "@/lib/api";
import { sb9Label } from "@/lib/zoning";
import { cn } from "@/lib/utils";
import { CitationChip } from "./CitationChip";

const TONE: Record<Sb9Eligibility, string> = {
  likely: "bg-pass-soft text-pass",
  conditional: "bg-warn-soft text-warn",
  unlikely: "bg-fail-soft text-fail",
  not_applicable: "bg-neutral-soft text-neutral-ink",
};

/** Coloured verdict pill shared by the SB 9 and ADU cards. */
export function VerdictPill({ label, className }: { label: string; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center rounded-md px-2 py-0.5 text-xs font-semibold",
        className,
      )}
    >
      {label}
    </span>
  );
}

/** SB 9 (urban lot split / two-unit development) screening result with reasons. */
export function Sb9Card({ sb9 }: { sb9: ReportSb9 }) {
  return (
    <div className="flex flex-col rounded-xl border bg-card p-5" data-sb9={sb9.eligibility}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-[15px] font-semibold">SB 9</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Urban lot split and two-unit development
          </p>
        </div>
        <VerdictPill label={sb9Label(sb9.eligibility)} className={TONE[sb9.eligibility]} />
      </div>
      {sb9.reasons.length > 0 ? (
        <ul className="mt-4 space-y-1.5 text-sm leading-6">
          {sb9.reasons.map((reason) => (
            <li key={reason} className="flex gap-2">
              <span className="mt-[11px] size-1 shrink-0 rounded-full bg-foreground/50" aria-hidden="true" />
              <span>{reason}</span>
            </li>
          ))}
        </ul>
      ) : (
        sb9.summary && <p className="mt-4 text-sm leading-6 text-muted-foreground">{sb9.summary}</p>
      )}
      <div className="mt-auto flex flex-wrap items-center justify-between gap-2 pt-4 text-xs text-muted-foreground">
        <span>A screening, not a determination.</span>
        {sb9.citation && <CitationChip citation={sb9.citation} />}
      </div>
    </div>
  );
}
