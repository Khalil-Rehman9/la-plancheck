import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { ReportSb9, Sb9Eligibility } from "@/lib/api";
import { sb9Label } from "@/lib/zoning";
import { cn } from "@/lib/utils";
import { CitationChip } from "./CitationChip";

const ELIGIBILITY_CLASSES: Record<Sb9Eligibility, string> = {
  likely:
    "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-200",
  conditional:
    "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200",
  unlikely: "border-red-200 bg-red-50 text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200",
  not_applicable: "border-border text-muted-foreground",
};

/** SB 9 (urban lot split / two-unit) screening result with reasons. */
export function Sb9Card({ sb9 }: { sb9: ReportSb9 }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          SB 9
          <Badge variant="outline" className={cn(ELIGIBILITY_CLASSES[sb9.eligibility])}>
            {sb9Label(sb9.eligibility)}
          </Badge>
        </CardTitle>
        <CardDescription>
          Urban lot split and two-unit development screening (Gov. Code 65852.21 / 66411.7; LAMC
          implementation). A screening, not a determination.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {sb9.summary && <p className="text-sm text-muted-foreground">{sb9.summary}</p>}
        {sb9.reasons.length > 0 ? (
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {sb9.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-muted-foreground">No reasons recorded.</p>
        )}
        {sb9.citation && <CitationChip citation={sb9.citation} />}
      </CardContent>
    </Card>
  );
}
