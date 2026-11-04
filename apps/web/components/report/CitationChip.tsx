import { ExternalLink } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Citation } from "@/lib/api";
import { citationLabel } from "@/lib/zoning";

/**
 * Small "LAMC 12.21.1 A.1" chip; links to the code when a URL is known, tooltip shows the title.
 * Long citations wrap instead of inheriting Badge's `whitespace-nowrap shrink-0`, so a chip can
 * never force a flex-wrap row or grid cell wider than the viewport. The span fallback is
 * focusable when it carries a tooltip so the title is reachable without a mouse.
 */
export function CitationChip({ citation }: { citation: Citation }) {
  const label = citationLabel(citation);
  const chip = (
    <Badge
      variant="outline"
      className="h-auto max-w-full shrink font-mono text-[11px] font-normal whitespace-normal text-left"
      asChild={!!citation.url}
    >
      {citation.url ? (
        <a href={citation.url} target="_blank" rel="noreferrer noopener">
          {label}
          <ExternalLink aria-hidden="true" />
        </a>
      ) : (
        <span tabIndex={citation.title ? 0 : undefined}>{label}</span>
      )}
    </Badge>
  );
  if (!citation.title) return chip;
  return (
    <Tooltip>
      <TooltipTrigger asChild>{chip}</TooltipTrigger>
      <TooltipContent>{citation.title}</TooltipContent>
    </Tooltip>
  );
}
