import { ListChecks } from "lucide-react";

import { CitationChip } from "@/components/report/CitationChip";
import { NeedsVerificationBadge } from "@/components/report/EnvelopeTable";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { Correction, CorrectionFrequency } from "@/lib/plancheck";

const FREQUENCY_LABELS: Record<CorrectionFrequency, string> = {
  very_common: "very common",
  common: "common",
  occasional: "occasional",
};

/**
 * "Commonly cited for projects like this": corrections LADBS / City Planning often write for
 * similar projects. They are context, never findings; the API never maps one to a `Finding`.
 */
export function CommonlyCitedPanel({ corrections }: { corrections: Correction[] }) {
  return (
    <Card data-commonly-cited={corrections.length}>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ListChecks className="size-4" aria-hidden="true" />
          Commonly cited for projects like this
        </CardTitle>
        <CardDescription>
          These are not findings. They are correction items plan checkers frequently write for
          similar projects, listed so the set can be checked for them before submittal. Each cites
          the LAMC or Government Code; rows marked &quot;needs verification&quot; were written from
          knowledge of correction sheets and have not been verified against the published text.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {corrections.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No commonly cited items are recorded for this project type and site.
          </p>
        ) : (
          <ol className="space-y-3">
            {corrections.map((c) => (
              <li
                key={c.correction_id}
                className="rounded-md border p-3 text-sm"
                data-correction={c.correction_id}
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge variant="secondary" className="font-normal">
                    {c.topic.replace(/_/g, " ")}
                  </Badge>
                  <Badge variant="outline" className="font-normal text-muted-foreground">
                    {FREQUENCY_LABELS[c.frequency] ?? c.frequency}
                  </Badge>
                  {c.source === "model" && (
                    <Badge variant="outline" className="font-normal text-muted-foreground">
                      predicted
                    </Badge>
                  )}
                  <span className="ml-auto font-mono text-[11px] text-muted-foreground">
                    {c.correction_id}
                  </span>
                </div>
                <p className="mt-2">{c.text}</p>
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  <CitationChip citation={c.citation} />
                  {c.review_status === "needs_verification" && <NeedsVerificationBadge />}
                </div>
                {c.notes && <p className="mt-1 text-xs text-muted-foreground">{c.notes}</p>}
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}
