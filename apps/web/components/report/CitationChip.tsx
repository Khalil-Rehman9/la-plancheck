import { ExternalLink } from "lucide-react";

import type { Citation } from "@/lib/api";
import { citationLabel } from "@/lib/zoning";
import { cn } from "@/lib/utils";

/**
 * Quiet code reference, e.g. "LAMC 12.21.1 A.1": a text link when the code URL is known, plain
 * text otherwise. The section title is available on hover and to screen readers.
 */
export function CitationChip({ citation, className }: { citation: Citation; className?: string }) {
  const label = citationLabel(citation);
  const classes = cn(
    "tnum inline-flex max-w-full items-center gap-1 align-baseline text-xs leading-5 text-muted-foreground",
    citation.url && "underline-offset-2 hover:text-foreground hover:underline",
    className,
  );
  const title = citation.title ?? undefined;
  const inner = (
    <>
      <span className="truncate">{label}</span>
      {citation.title && <span className="sr-only">, {citation.title}</span>}
    </>
  );
  if (citation.url) {
    return (
      <a href={citation.url} target="_blank" rel="noreferrer noopener" title={title} className={classes}>
        {inner}
        <ExternalLink className="size-3 shrink-0 opacity-60" aria-hidden="true" />
      </a>
    );
  }
  return (
    <span title={title} className={classes}>
      {inner}
    </span>
  );
}
