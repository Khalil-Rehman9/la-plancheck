import type { FlagSeverity, ReportFlag } from "@/lib/api";
import { flagBuckets, flagDetail, shortFlagLabel } from "@/lib/report-summary";
import { cn } from "@/lib/utils";
import { CitationChip } from "./CitationChip";
import { SectionHeading } from "./SectionHeading";

const SEVERITY: Record<FlagSeverity, { dot: string; label: string }> = {
  blocker: { dot: "bg-fail", label: "Likely blocker" },
  caution: { dot: "bg-warn", label: "Adds review steps" },
  info: { dot: "bg-neutral-ink/60", label: "Note" },
};

function AppliesRow({ flag }: { flag: ReportFlag }) {
  const detail = flagDetail(flag);
  const sev = SEVERITY[flag.severity] ?? SEVERITY.info;
  return (
    <li className="flex gap-3.5 px-5 py-4" data-flag={flag.key} data-severity={flag.severity}>
      <span className={cn("mt-[7px] size-2 shrink-0 rounded-full", sev.dot)} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
          <h3 className="text-sm font-semibold">{shortFlagLabel(flag.label)}</h3>
          {detail && detail !== flag.label && (
            <span className="text-sm text-muted-foreground">{detail}</span>
          )}
          <span className="ml-auto text-xs text-muted-foreground">{sev.label}</span>
        </div>
        {flag.explanation && <p className="mt-1.5 text-sm leading-6 text-foreground/90">{flag.explanation}</p>}
        {flag.impact && (
          <p className="mt-1 text-sm leading-6 text-muted-foreground">
            <span className="font-medium text-foreground/80">For a project: </span>
            {flag.impact}
          </p>
        )}
        {flag.citation && (
          <div className="mt-2">
            <CitationChip citation={flag.citation} />
          </div>
        )}
      </div>
    </li>
  );
}

function ChipList({
  title,
  note,
  flags,
  tone,
}: {
  title: string;
  note?: string;
  flags: ReportFlag[];
  tone: "absent" | "unknown";
}) {
  return (
    <div className="mt-5">
      <h3 className="text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
        {title} <span className="tnum font-normal">({flags.length})</span>
      </h3>
      {note && <p className="mt-1 text-xs text-muted-foreground">{note}</p>}
      <ul className="mt-2 flex flex-wrap gap-1.5">
        {flags.map((f) => (
          <li
            key={f.key}
            data-flag={f.key}
            data-flag-status={f.status}
            title={f.label}
            className={cn(
              "rounded-md border px-2 py-1 text-xs",
              tone === "absent"
                ? "bg-card text-muted-foreground"
                : "border-dashed bg-transparent text-muted-foreground/90",
            )}
          >
            {shortFlagLabel(f.label)}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Overlays and hazards: what applies (with what it means), what was checked and absent, what could not be evaluated. */
export function FlagsList({ flags, id = "overlays" }: { flags: ReportFlag[]; id?: string }) {
  const buckets = flagBuckets(flags);
  const evaluated = buckets.applies.length + buckets.absent.length;
  return (
    <section id={id} className="scroll-mt-20" data-flags={flags.length}>
      <SectionHeading
        title="Overlays and hazards"
        description="Map layers that add review steps, limits or reports to a project on this lot."
        aside={
          <span className="tnum text-xs text-muted-foreground">
            {buckets.applies.length} apply · {buckets.absent.length} not present ·{" "}
            {buckets.unknown.length} not evaluated
          </span>
        }
      />
      {evaluated === 0 && buckets.unknown.length === 0 ? (
        <p className="rounded-xl border bg-card px-5 py-4 text-sm text-muted-foreground">
          No overlay or hazard datasets were checked.
        </p>
      ) : buckets.applies.length === 0 ? (
        <p className="rounded-xl border bg-card px-5 py-4 text-sm text-muted-foreground">
          None of the {evaluated} layers checked intersects this lot.
        </p>
      ) : (
        <ul className="divide-y rounded-xl border bg-card">
          {buckets.applies.map((f) => (
            <AppliesRow key={f.key} flag={f} />
          ))}
        </ul>
      )}
      {buckets.absent.length > 0 && (
        <ChipList title="Checked, not present" flags={buckets.absent} tone="absent" />
      )}
      {buckets.unknown.length > 0 && (
        <ChipList
          title="Not evaluated"
          note="These layers are not loaded in the current data source. Check them on ZIMAS before relying on this report."
          flags={buckets.unknown}
          tone="unknown"
        />
      )}
    </section>
  );
}
