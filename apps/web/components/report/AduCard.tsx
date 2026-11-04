import type { ReportAdu } from "@/lib/api";
import { envelopeDisplay } from "@/lib/report-summary";
import { CitationChip } from "./CitationChip";
import { NeedsVerificationBadge } from "./EnvelopeTable";
import { VerdictPill } from "./Sb9Card";

/** ADU / JADU allowances for the parcel as a compact list of standards. */
export function AduCard({ adu }: { adu: ReportAdu }) {
  const unverified = adu.items.some((i) => i.review_status === "needs_verification");
  return (
    <div className="flex flex-col rounded-xl border bg-card p-5" data-adu={adu.allowed ? "allowed" : "not-allowed"}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="text-[15px] font-semibold">Accessory dwelling units</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">State ADU law and LAMC 12.22 A.33</p>
        </div>
        <VerdictPill
          label={adu.allowed ? "Allowed" : "Not in rule pack"}
          className={adu.allowed ? "bg-pass-soft text-pass" : "bg-neutral-soft text-neutral-ink"}
        />
      </div>
      {adu.items.length > 0 && (
        <dl className="mt-4 divide-y">
          {adu.items.map((item) => {
            const { primary, qualifier: rest } = envelopeDisplay(item);
            return (
              <div key={item.key} className="py-2 first:pt-0 last:pb-0">
                <div className="flex items-baseline justify-between gap-4 text-sm">
                  <dt className="text-muted-foreground">{item.label.replace(/^ADU /, "")}</dt>
                  <dd className="tnum text-right font-medium">{primary}</dd>
                </div>
                {rest && <p className="mt-0.5 text-xs leading-4 text-muted-foreground">{rest}</p>}
              </div>
            );
          })}
        </dl>
      )}
      {adu.notes.length > 0 && (
        <ul className="mt-3 space-y-1 text-xs leading-5 text-muted-foreground">
          {adu.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      <div className="mt-auto flex flex-wrap items-center justify-between gap-2 pt-4">
        {unverified ? <NeedsVerificationBadge /> : <span />}
        {adu.citation && <CitationChip citation={adu.citation} />}
      </div>
    </div>
  );
}
