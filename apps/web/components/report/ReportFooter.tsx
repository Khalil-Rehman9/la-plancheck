import type { ReportData, ReportEnvelope } from "@/lib/api";
import { formatDateTime } from "@/lib/zoning";
import { SectionHeading } from "./SectionHeading";

interface ReportFooterProps {
  data: ReportData;
  generatedAt: string;
  reportId: string;
  schemaVersion: string;
  envelope?: ReportEnvelope;
  warnings?: string[];
  id?: string;
}

/** "About this report": data source, rule pack, notes on the data and the report identity. */
export function ReportFooter({
  data,
  generatedAt,
  reportId,
  schemaVersion,
  envelope,
  warnings = [],
  id = "about",
}: ReportFooterProps) {
  const vintages = Object.entries(data.vintage);
  const facts: Array<[string, React.ReactNode]> = [
    [
      "Zoning and hazard data",
      data.mode === "postgis" ? "Seeded PostGIS layers (LA GeoHub, LA County)" : "Recorded offline fixtures",
    ],
    ["Generated", formatDateTime(generatedAt)],
  ];
  if (envelope) {
    facts.splice(1, 0, [
      "Rule pack",
      `${envelope.rules_pack} ${envelope.rules_version}, effective ${envelope.effective_date}`,
    ]);
  }
  return (
    <section id={id} className="scroll-mt-20" data-report-about>
      <SectionHeading title="About this report" />
      <div className="rounded-xl border bg-card px-5 py-4 text-sm">
        <dl className="grid gap-x-8 gap-y-2 sm:grid-cols-[max-content_1fr]">
          {facts.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="font-medium">{value}</dd>
            </div>
          ))}
          <dt className="text-muted-foreground">Report ID</dt>
          <dd className="font-mono text-xs leading-5 break-all">
            {reportId} <span className="text-muted-foreground">· schema {schemaVersion}</span>
          </dd>
        </dl>
        {warnings.length > 0 && (
          <div className="mt-4 border-t pt-4">
            <h3 className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
              Notes on the data
            </h3>
            <ul className="mt-2 space-y-1.5 text-sm leading-6 text-muted-foreground">
              {warnings.map((w) => (
                <li key={w} className="flex gap-2">
                  <span className="mt-[11px] size-1 shrink-0 rounded-full bg-muted-foreground/60" aria-hidden="true" />
                  <span>{w}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {vintages.length > 0 && (
          <details className="mt-4 border-t pt-3 text-xs text-muted-foreground">
            <summary className="cursor-pointer select-none hover:text-foreground">
              Dataset vintages ({vintages.length})
            </summary>
            <dl className="mt-2 grid grid-cols-2 gap-x-6 gap-y-1 sm:grid-cols-3">
              {vintages.map(([key, date]) => (
                <div key={key} className="flex min-w-0 justify-between gap-2">
                  <dt className="truncate">{key.replace(/_/g, " ")}</dt>
                  <dd className="tnum shrink-0">{date ?? "unknown"}</dd>
                </div>
              ))}
            </dl>
          </details>
        )}
      </div>
    </section>
  );
}
