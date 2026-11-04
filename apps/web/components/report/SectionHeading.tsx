import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

interface SectionHeadingProps {
  title: string;
  description?: string;
  /** Right-aligned extra (counts, version, a link). */
  aside?: ReactNode;
  className?: string;
}

/** Heading row shared by every report section. */
export function SectionHeading({ title, description, aside, className }: SectionHeadingProps) {
  return (
    <div className={cn("mb-4 flex flex-wrap items-end justify-between gap-x-6 gap-y-1", className)}>
      <div className="min-w-0">
        <h2 className="text-[17px] font-semibold tracking-tight">{title}</h2>
        {description && (
          <p className="mt-0.5 max-w-prose text-sm text-muted-foreground">{description}</p>
        )}
      </div>
      {aside && <div className="shrink-0">{aside}</div>}
    </div>
  );
}
