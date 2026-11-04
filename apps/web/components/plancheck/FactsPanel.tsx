"use client";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatFactValue, type FactMethod, type ProposalFact } from "@/lib/plancheck";
import { cn } from "@/lib/utils";

const METHOD_LABELS: Record<FactMethod, string> = {
  text_table: "text table",
  dimension_string: "dimension string",
  vision: "vision model",
  computed: "computed",
  manual: "entered",
};

interface FactsPanelProps {
  facts: ProposalFact[];
  /** Jump the viewer to a sheet (no finding selected). */
  onJump?: (pageIndex: number) => void;
}

/** Thin confidence bar: red below 0.6, amber below 0.8, green above. */
export function ConfidenceBar({ value }: { value: number }) {
  const pct = Math.max(0, Math.min(100, Math.round(value * 100)));
  const tone = value < 0.6 ? "bg-red-500" : value < 0.8 ? "bg-amber-500" : "bg-green-600";
  return (
    <div className="flex items-center gap-2" title={`confidence ${value.toFixed(2)}`}>
      <div
        className="h-1.5 w-16 overflow-hidden rounded-full bg-muted"
        role="meter"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        aria-label="extraction confidence"
      >
        <div className={cn("h-full rounded-full", tone)} style={{ width: `${pct}%` }} />
      </div>
      <span className="font-mono text-[11px] text-muted-foreground">{value.toFixed(2)}</span>
    </div>
  );
}

/** Table of extracted facts: value/unit, confidence, method, source sheet. needs_info is never guessed. */
export function FactsPanel({ facts, onJump }: FactsPanelProps) {
  const needsInfo = facts.filter((f) => f.status === "needs_info").length;
  return (
    <Card data-facts-panel={facts.length}>
      <CardHeader>
        <CardTitle>Facts read from the drawings</CardTitle>
        <CardDescription>
          {facts.length} fact{facts.length === 1 ? "" : "s"}
          {needsInfo > 0 && `, ${needsInfo} below the confidence threshold (needs info - not guessed)`}
          . Each value shows how it was read and where. Site facts (lot area, width, depth) come
          from the Assessor parcel, not from the drawings.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {facts.length === 0 ? (
          <p className="text-sm text-muted-foreground">No facts were read from this set.</p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Fact</TableHead>
                <TableHead>Value</TableHead>
                <TableHead>Confidence</TableHead>
                <TableHead>Method</TableHead>
                <TableHead>Sheet</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {facts.map((fact) => {
                const pages = Array.from(
                  new Map(fact.sources.map((s) => [s.page_index, s])).values(),
                );
                return (
                  <TableRow key={fact.key} data-fact-row={fact.key} data-status={fact.status}>
                    <TableCell className="align-top">
                      <div className="font-medium">{fact.label}</div>
                      <div className="font-mono text-[11px] text-muted-foreground">{fact.key}</div>
                    </TableCell>
                    <TableCell className="align-top whitespace-normal">
                      {fact.status === "needs_info" ? (
                        <div className="space-y-1">
                          <Badge
                            variant="outline"
                            className="border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200"
                          >
                            needs info - not guessed
                          </Badge>
                          <p className="text-xs text-muted-foreground">
                            {fact.note ?? "Not found or below the confidence threshold."}
                          </p>
                        </div>
                      ) : (
                        <div>
                          <span className="font-mono">{formatFactValue(fact.value, fact.unit)}</span>
                          {fact.note && (
                            <p className="text-xs text-muted-foreground">{fact.note}</p>
                          )}
                        </div>
                      )}
                    </TableCell>
                    <TableCell className="align-top">
                      <ConfidenceBar value={fact.confidence} />
                    </TableCell>
                    <TableCell className="align-top text-xs text-muted-foreground">
                      {METHOD_LABELS[fact.method] ?? fact.method}
                    </TableCell>
                    <TableCell className="align-top">
                      {pages.length === 0 ? (
                        <span className="text-xs text-muted-foreground">—</span>
                      ) : (
                        <div className="flex flex-wrap gap-1">
                          {pages.map((s) => (
                            <button
                              key={s.page_index}
                              type="button"
                              className="rounded border px-1.5 py-0.5 font-mono text-[11px] hover:bg-accent"
                              onClick={() => onJump?.(s.page_index)}
                              title={s.raw_text ? `"${s.raw_text}"` : undefined}
                            >
                              {s.sheet_number ?? `p.${s.page_index + 1}`}
                            </button>
                          ))}
                        </div>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}
