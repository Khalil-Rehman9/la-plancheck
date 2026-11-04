import { Badge } from "@/components/ui/badge";
import type { ReportData } from "@/lib/api";
import { formatDateTime } from "@/lib/zoning";

interface ReportFooterProps {
  data: ReportData;
  generatedAt: string;
  reportId: string;
  schemaVersion: string;
}

/** Data mode, dataset vintages and report identity. */
export function ReportFooter({ data, generatedAt, reportId, schemaVersion }: ReportFooterProps) {
  const vintages = Object.entries(data.vintage);
  return (
    <section className="rounded-lg border bg-muted/30 p-4 text-xs text-muted-foreground">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium text-foreground">Data</span>
        <Badge variant={data.mode === "postgis" ? "secondary" : "outline"}>
          {data.mode === "postgis" ? "PostGIS (seeded layers)" : "offline fixtures"}
        </Badge>
        <span>Generated {formatDateTime(generatedAt)}</span>
        <span className="font-mono">
          report {reportId} · schema {schemaVersion}
        </span>
      </div>
      {vintages.length > 0 && (
        <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-3 lg:grid-cols-4">
          {vintages.map(([key, date]) => (
            <div key={key} className="flex min-w-0 justify-between gap-2">
              <dt className="font-mono break-all">{key}</dt>
              <dd className="shrink-0">{date ?? "unknown"}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}
