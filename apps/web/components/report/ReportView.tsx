import { AlertTriangle } from "lucide-react";

import { ParcelMap } from "@/components/ParcelMap";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import type { FeasibilityReport } from "@/lib/api";
import { AduCard } from "./AduCard";
import { DisclaimerBanner } from "./DisclaimerBanner";
import { EnvelopeTable } from "./EnvelopeTable";
import { FlagsList } from "./FlagsList";
import { ParcelCard } from "./ParcelCard";
import { ReportActions } from "./ReportActions";
import { ReportFooter } from "./ReportFooter";
import { Sb9Card } from "./Sb9Card";
import { SummaryCard } from "./SummaryCard";
import { ZoningCard } from "./ZoningCard";

/** The full feasibility report layout. */
export function ReportView({ report }: { report: FeasibilityReport }) {
  const title =
    report.parcel.situs_address ??
    report.location.matched_address ??
    report.input.address ??
    report.parcel.apn;
  return (
    <article className="space-y-6">
      <DisclaimerBanner text={report.disclaimer} />

      <header className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
            Feasibility pre-check
          </p>
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">{title}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            APN <span className="font-mono">{report.parcel.apn}</span> · zone{" "}
            <span className="font-mono">{report.zoning.zone_string}</span>
          </p>
        </div>
        <ReportActions report={report} />
      </header>

      {report.warnings.length > 0 && (
        <Alert>
          <AlertTriangle aria-hidden="true" />
          <AlertTitle>Warnings</AlertTitle>
          <AlertDescription>
            <ul className="list-disc pl-5">
              {report.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}

      <div className="grid gap-6 lg:grid-cols-2 [&>*]:min-w-0">
        <ParcelMap
          geometry={report.parcel.geometry}
          centroid={report.parcel.centroid}
          className="h-72 lg:h-full lg:min-h-80"
        />
        <ParcelCard parcel={report.parcel} location={report.location} />
      </div>

      <ZoningCard zoning={report.zoning} />
      <EnvelopeTable envelope={report.envelope} />
      <FlagsList flags={report.flags} />

      <div className="grid gap-6 lg:grid-cols-2 [&>*]:min-w-0">
        <Sb9Card sb9={report.sb9} />
        <AduCard adu={report.adu} />
      </div>

      {report.summary && <SummaryCard summary={report.summary} />}

      <ReportFooter
        data={report.data}
        generatedAt={report.generated_at}
        reportId={report.report_id}
        schemaVersion={report.schema_version}
      />

      <DisclaimerBanner text={report.disclaimer} />
    </article>
  );
}
