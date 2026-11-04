import Markdown from "react-markdown";

import type { ReportSummary } from "@/lib/api";
import { SectionHeading } from "./SectionHeading";

/** Written summary (markdown) with a byline saying who wrote it. The summary explains; rules decide. */
export function SummaryCard({ summary, id = "summary" }: { summary: ReportSummary; id?: string }) {
  const isModel = summary.generated_by === "claude_agent_sdk";
  return (
    <section id={id} className="scroll-mt-20" data-summary={summary.generated_by}>
      <SectionHeading
        title="Summary"
        description={
          isModel
            ? `Written by Claude${summary.model ? ` (${summary.model})` : ""} from the computed results. It explains; the rules decide.`
            : "Template summary written from the computed results. Set an Anthropic API key for a written one."
        }
      />
      <div className="rounded-xl border bg-card px-6 py-5">
        <div className="report-markdown">
          <Markdown>{summary.text}</Markdown>
        </div>
        {summary.citations.length > 0 && (
          <p className="mt-5 border-t pt-3 text-xs leading-5 text-muted-foreground">
            <span className="font-medium text-foreground/80">Sections cited: </span>
            {summary.citations.join(" · ")}
          </p>
        )}
      </div>
    </section>
  );
}
