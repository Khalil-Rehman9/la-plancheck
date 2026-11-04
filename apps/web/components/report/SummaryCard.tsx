import { Bot, FileText } from "lucide-react";
import Markdown from "react-markdown";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { ReportSummary } from "@/lib/api";

/** Written summary (markdown) with a badge saying who wrote it. The summary explains; rules decide. */
export function SummaryCard({ summary }: { summary: ReportSummary }) {
  const isModel = summary.generated_by === "claude_agent_sdk";
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          Summary
          <Badge variant="secondary" className="font-normal">
            {isModel ? <Bot aria-hidden="true" /> : <FileText aria-hidden="true" />}
            {isModel ? `Claude · ${summary.model ?? "model"}` : "template"}
          </Badge>
        </CardTitle>
        <CardDescription>
          Written from the computed results above. It explains; it does not decide.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="report-markdown">
          <Markdown>{summary.text}</Markdown>
        </div>
        {(summary.citations.length > 0 || summary.tool_calls.length > 0) && (
          <dl className="grid gap-2 border-t pt-3 text-xs text-muted-foreground sm:grid-cols-2">
            {summary.citations.length > 0 && (
              <div>
                <dt className="font-medium text-foreground">Citations</dt>
                <dd className="mt-1 flex flex-wrap gap-1">
                  {summary.citations.map((c) => (
                    <Badge key={c} variant="outline" className="font-mono text-[11px] font-normal">
                      {c}
                    </Badge>
                  ))}
                </dd>
              </div>
            )}
            {summary.tool_calls.length > 0 && (
              <div>
                <dt className="font-medium text-foreground">Tools used</dt>
                <dd className="mt-1 font-mono">{summary.tool_calls.join(", ")}</dd>
              </div>
            )}
          </dl>
        )}
      </CardContent>
    </Card>
  );
}
