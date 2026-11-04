import { ParcelMap } from "@/components/ParcelMap";
import type { FeasibilityReport, ReportZoning } from "@/lib/api";
import { headlineFlags, shortFlagLabel, titleCaseAddress } from "@/lib/report-summary";
import { formatZone } from "@/lib/zoning";
import { cn } from "@/lib/utils";
import { AduCard } from "./AduCard";
import { DisclaimerBanner, NoticeBar } from "./DisclaimerBanner";
import { EnvelopeTable } from "./EnvelopeTable";
import { FlagsList } from "./FlagsList";
import { KeyNumbers } from "./KeyNumbers";
import { ParcelCard } from "./ParcelCard";
import { ReportActions } from "./ReportActions";
import { ReportFooter } from "./ReportFooter";
import { Sb9Card } from "./Sb9Card";
import { SectionHeading } from "./SectionHeading";
import { SummaryCard } from "./SummaryCard";

const SECTIONS = [
  { id: "overlays", label: "Overlays and hazards" },
  { id: "envelope", label: "Zoning envelope" },
  { id: "sb9-adu", label: "SB 9 and ADUs" },
  { id: "summary", label: "Summary" },
  { id: "about", label: "About this report" },
];

/** The zone string as chips: class, height district, qualifiers, overlays. */
export function ZoneChips({ zoning, className }: { zoning: ReportZoning | string; className?: string }) {
  const chips = formatZone(zoning);
  return (
    <span className={cn("inline-flex flex-wrap items-center gap-1", className)} data-zone-chips>
      {chips.map((chip, i) => (
        <span
          key={`${chip.kind}-${chip.text}-${i}`}
          title={chip.title}
          className={cn(
            "tnum inline-flex items-center rounded-md px-1.5 py-0.5 text-xs font-medium",
            chip.kind === "class"
              ? "bg-foreground px-2 text-sm font-semibold text-background"
              : chip.kind === "qualifier"
                ? "bg-warn-soft text-warn"
                : "border bg-card text-foreground/80",
          )}
        >
          {chip.text}
        </span>
      ))}
    </span>
  );
}

interface ReportViewProps {
  report: FeasibilityReport;
  /** Inside another report (plan check): no notice bars, no page actions, smaller title. */
  embedded?: boolean;
}

/** The full feasibility report: header, key numbers, map and parcel, then the sections. */
export function ReportView({ report, embedded = false }: ReportViewProps) {
  const title = titleCaseAddress(
    report.input.address ??
      report.location.matched_address ??
      report.parcel.situs_address ??
      report.parcel.apn,
  );
  const headline = headlineFlags(report.flags);
  const prefix = embedded ? "site-" : "";

  return (
    <article className="space-y-8" data-report={report.report_id}>
      {!embedded && <NoticeBar text={report.disclaimer} />}

      <header className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
        <div className="min-w-0">
          <p className="tnum text-xs font-medium tracking-wider text-muted-foreground uppercase">
            Feasibility pre-check · APN {report.parcel.apn}
          </p>
          {embedded ? (
            <h2 className="mt-1 text-xl font-semibold tracking-tight">{title}</h2>
          ) : (
            <h1 className="mt-1 text-2xl font-semibold tracking-tight sm:text-[28px] sm:leading-9">
              {title}
            </h1>
          )}
          <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm">
            <ZoneChips zoning={report.zoning} />
            {report.zoning.zone_description && (
              <span className="text-muted-foreground">{report.zoning.zone_description}</span>
            )}
            {headline.map((f) => (
              <span key={f.key} className="inline-flex items-center gap-1.5 text-foreground/90">
                <span
                  className={cn(
                    "size-1.5 rounded-full",
                    f.severity === "blocker" ? "bg-fail" : "bg-warn",
                  )}
                  aria-hidden="true"
                />
                {shortFlagLabel(f.label)}
              </span>
            ))}
            {report.zoning.split_zoning && (
              <span className="rounded-md bg-warn-soft px-1.5 py-0.5 text-xs font-medium text-warn">
                Split zoning
              </span>
            )}
          </div>
        </div>
        {!embedded && <ReportActions report={report} />}
      </header>

      <KeyNumbers report={report} />

      <div className="grid gap-8 lg:grid-cols-[320px_minmax(0,1fr)] xl:grid-cols-[360px_minmax(0,1fr)]">
        <aside className="space-y-4 lg:sticky lg:top-16 lg:self-start">
          <ParcelMap
            geometry={report.parcel.geometry}
            centroid={report.parcel.centroid}
            className="aspect-[4/3] w-full overflow-hidden rounded-xl border"
          />
          <ParcelCard parcel={report.parcel} location={report.location} flags={report.flags} />
          {!embedded && (
            <nav aria-label="Report sections" className="hidden lg:block">
              <ul className="space-y-0.5 text-sm">
                {SECTIONS.filter((s) => s.id !== "summary" || report.summary).map((s) => (
                  <li key={s.id}>
                    <a
                      href={`#${prefix}${s.id}`}
                      className="block rounded-md px-2.5 py-1.5 text-muted-foreground hover:bg-accent hover:text-foreground"
                    >
                      {s.label}
                    </a>
                  </li>
                ))}
              </ul>
            </nav>
          )}
        </aside>

        <div className="min-w-0 space-y-10">
          <FlagsList flags={report.flags} id={`${prefix}overlays`} />
          <EnvelopeTable envelope={report.envelope} zoning={report.zoning} id={`${prefix}envelope`} />
          <section id={`${prefix}sb9-adu`} className="scroll-mt-20">
            <SectionHeading
              title="SB 9 and ADUs"
              description="State-law allowances screened against this parcel's zone and overlays."
            />
            <div className="grid gap-4 sm:grid-cols-2 [&>*]:min-w-0">
              <Sb9Card sb9={report.sb9} />
              <AduCard adu={report.adu} />
            </div>
          </section>
          {report.summary && <SummaryCard summary={report.summary} id={`${prefix}summary`} />}
          <ReportFooter
            data={report.data}
            generatedAt={report.generated_at}
            reportId={report.report_id}
            schemaVersion={report.schema_version}
            envelope={report.envelope}
            warnings={report.warnings}
            id={`${prefix}about`}
          />
        </div>
      </div>

      {!embedded && <DisclaimerBanner text={report.disclaimer} />}
    </article>
  );
}
