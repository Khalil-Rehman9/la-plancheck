import { CitationChip } from "@/components/report/CitationChip";
import { NeedsVerificationBadge } from "@/components/report/EnvelopeTable";
import { SectionHeading } from "@/components/report/SectionHeading";
import type { Correction, CorrectionFrequency } from "@/lib/plancheck";

const FREQUENCY_LABELS: Record<CorrectionFrequency, string> = {
  very_common: "Very common",
  common: "Common",
  occasional: "Occasional",
};

/**
 * "Commonly cited for projects like this": corrections LADBS / City Planning often write for
 * similar projects. They are context, never findings; the API never maps one to a `Finding`.
 */
export function CommonlyCitedPanel({ corrections, id = "commonly-cited" }: { corrections: Correction[]; id?: string }) {
  return (
    <section id={id} className="scroll-mt-20" data-commonly-cited={corrections.length}>
      <SectionHeading
        title="Commonly cited for projects like this"
        description="Correction items plan checkers often write for similar projects, so the set can be checked for them before submittal. These are not findings."
        aside={<span className="tnum text-xs text-muted-foreground">{corrections.length} items</span>}
      />
      {corrections.length === 0 ? (
        <p className="rounded-xl border bg-card px-5 py-4 text-sm text-muted-foreground">
          No commonly cited items are recorded for this project type and site.
        </p>
      ) : (
        <ol className="grid gap-px overflow-hidden rounded-xl border bg-border lg:grid-cols-2">
          {corrections.map((c) => (
            <li key={c.correction_id} className="bg-card px-5 py-4" data-correction={c.correction_id}>
              <div className="flex items-baseline justify-between gap-3 text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
                <span>{c.topic.replace(/_/g, " ")}</span>
                <span className="font-medium normal-case tracking-normal">
                  {FREQUENCY_LABELS[c.frequency] ?? c.frequency}
                  {c.source === "model" && " · predicted"}
                </span>
              </div>
              <p className="mt-1.5 text-sm leading-6">{c.text}</p>
              <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
                <CitationChip citation={c.citation} />
                {c.review_status === "needs_verification" && <NeedsVerificationBadge />}
              </div>
              {c.notes && <p className="mt-1.5 text-xs leading-5 text-muted-foreground">{c.notes}</p>}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
