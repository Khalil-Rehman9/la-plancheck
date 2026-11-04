import { ShieldAlert } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * One-line notice shown under the page title on every report-like page. The full text sits in a
 * disclosure so the sentence stays short; the element is `role="alert"` so it is announced.
 */
export function NoticeBar({ text, className }: { text: string; className?: string }) {
  return (
    <div
      role="alert"
      data-notice-bar
      className={cn(
        "flex items-start gap-2.5 rounded-lg border border-warn/25 bg-warn-soft px-3.5 py-2.5 text-[13px] leading-5",
        className,
      )}
    >
      <ShieldAlert className="mt-0.5 size-4 shrink-0 text-warn" aria-hidden="true" />
      <details className="group min-w-0 flex-1">
        <summary className="flex cursor-pointer list-none flex-wrap items-baseline gap-x-2 marker:hidden [&::-webkit-details-marker]:hidden">
          <span className="font-semibold text-foreground">Pre-check, not approval.</span>
          <span className="text-muted-foreground">
            Verify with LADBS and Los Angeles City Planning before relying on it.
          </span>
          <span className="ml-auto text-xs text-muted-foreground underline-offset-4 group-open:hidden hover:underline">
            Read the full notice
          </span>
          <span className="ml-auto hidden text-xs text-muted-foreground underline-offset-4 group-open:inline hover:underline">
            Hide
          </span>
        </summary>
        <p className="mt-2 max-w-prose text-muted-foreground">{text}</p>
      </details>
    </div>
  );
}

/** The complete disclaimer, shown once at the end of every report. */
export function DisclaimerBanner({ text, className }: { text: string; className?: string }) {
  return (
    <div
      role="alert"
      data-slot="alert"
      className={cn(
        "flex items-start gap-3 rounded-lg border border-warn/25 bg-warn-soft px-4 py-3.5 text-sm leading-6",
        className,
      )}
    >
      <ShieldAlert className="mt-1 size-4 shrink-0 text-warn" aria-hidden="true" />
      <div className="min-w-0">
        <p className="font-semibold text-foreground">Pre-check, not approval</p>
        <p className="mt-0.5 max-w-prose text-muted-foreground">{text}</p>
      </div>
    </div>
  );
}
