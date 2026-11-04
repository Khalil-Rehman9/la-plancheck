import { findingStatusLabel, type MarkupStatus } from "@/lib/plancheck";
import { cn } from "@/lib/utils";

const PILL: Record<MarkupStatus, string> = {
  fail: "bg-fail-soft text-fail",
  needs_info: "bg-warn-soft text-warn",
  pass: "bg-pass-soft text-pass",
  not_applicable: "bg-neutral-soft text-neutral-ink",
  fact: "bg-fact-soft text-fact",
};

const DOT: Record<MarkupStatus, string> = {
  fail: "bg-fail",
  needs_info: "bg-warn",
  pass: "bg-pass",
  not_applicable: "bg-neutral-ink/60",
  fact: "bg-fact",
};

const TEXT: Record<MarkupStatus, string> = {
  fail: "text-fail",
  needs_info: "text-warn",
  pass: "text-pass",
  not_applicable: "text-neutral-ink",
  fact: "text-fact",
};

/** Tailwind classes for a status pill (fail red, needs_info amber, pass green, ...). */
export function statusClass(status: MarkupStatus, part: "pill" | "dot" | "text" = "pill"): string {
  const table = part === "dot" ? DOT : part === "text" ? TEXT : PILL;
  return table[status] ?? table.not_applicable;
}

/** Small coloured status pill, e.g. "Fail", "Needs info". Never says "approved" or "compliant". */
export function StatusBadge({ status, className }: { status: MarkupStatus; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center rounded px-1.5 py-px text-[11px] font-semibold tracking-wide uppercase",
        statusClass(status),
        className,
      )}
      data-status={status}
    >
      {findingStatusLabel(status)}
    </span>
  );
}

/** Coloured dot for a status. */
export function StatusDot({ status, className }: { status: MarkupStatus; className?: string }) {
  return (
    <span
      className={cn("inline-block size-2 shrink-0 rounded-full", statusClass(status, "dot"), className)}
      aria-hidden="true"
    />
  );
}
