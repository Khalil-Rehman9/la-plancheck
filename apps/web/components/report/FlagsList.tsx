import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { FlagStatus, ReportFlag } from "@/lib/api";
import { groupFlags, severityClass, statusLabel } from "@/lib/zoning";
import { cn } from "@/lib/utils";
import { CitationChip } from "./CitationChip";

const GROUP_TITLES: Record<FlagStatus, { title: string; blurb: string }> = {
  yes: { title: "Applies to this parcel", blurb: "Overlays and hazards that intersect the lot." },
  unknown: {
    title: "Unknown",
    blurb: "The dataset is not loaded in the current data mode. Check ZIMAS.",
  },
  no: { title: "Does not apply", blurb: "Checked, nothing intersects the lot." },
};

function FlagRow({ flag }: { flag: ReportFlag }) {
  const muted = flag.status === "no";
  return (
    <li
      className={cn(
        // min-w-0: grid items default to min-width:auto, which lets the nowrap badges below
        // force the row (and the page) wider than a phone viewport.
        "min-w-0 rounded-md border border-l-4 p-3",
        muted ? "border-l-border" : severityClass(flag.severity, "border"),
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className={cn("font-medium", muted && "text-muted-foreground")}>{flag.label}</span>
        <Badge
          variant="outline"
          className={cn(!muted && severityClass(flag.severity))}
          title={`Severity: ${flag.severity}`}
        >
          {muted ? statusLabel(flag.status) : flag.severity}
        </Badge>
        {flag.status === "unknown" && <Badge variant="secondary">unknown</Badge>}
        {flag.citation && <CitationChip citation={flag.citation} />}
      </div>
      {!muted && (
        <div className="mt-2 space-y-1 text-sm">
          {flag.explanation && <p>{flag.explanation}</p>}
          {flag.impact && (
            <p className="text-muted-foreground">
              <span className="font-medium text-foreground">Impact: </span>
              {flag.impact}
            </p>
          )}
        </div>
      )}
      {flag.source_dataset && (
        <p className="mt-2 text-xs text-muted-foreground">
          Source dataset: <span className="font-mono">{flag.source_dataset}</span>
        </p>
      )}
    </li>
  );
}

/** Flags grouped yes / unknown / no with severity colouring and explanations. */
export function FlagsList({ flags }: { flags: ReportFlag[] }) {
  const grouped = groupFlags(flags);
  const order: FlagStatus[] = ["yes", "unknown", "no"];
  return (
    <Card>
      <CardHeader>
        <CardTitle>Overlays and hazards</CardTitle>
        <CardDescription>
          {grouped.yes.length} apply, {grouped.unknown.length} unknown, {grouped.no.length} do
          not apply. Severity: blocker (red), caution (amber), info (slate).
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        {order.map((status) =>
          grouped[status].length === 0 ? null : (
            <section key={status}>
              <h3 className="text-sm font-semibold">{GROUP_TITLES[status].title}</h3>
              <p className="text-xs text-muted-foreground">{GROUP_TITLES[status].blurb}</p>
              <ul className={cn("mt-2 grid gap-2", status === "no" && "sm:grid-cols-2")}>
                {grouped[status].map((flag) => (
                  <FlagRow key={flag.key} flag={flag} />
                ))}
              </ul>
            </section>
          ),
        )}
        {flags.length === 0 && (
          <p className="text-sm text-muted-foreground">No overlay or hazard datasets were checked.</p>
        )}
      </CardContent>
    </Card>
  );
}
