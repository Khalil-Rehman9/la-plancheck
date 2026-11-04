import { Badge } from "@/components/ui/badge";
import { findingStatusLabel, type MarkupStatus } from "@/lib/plancheck";
import { cn } from "@/lib/utils";

const STATUS_CLASSES: Record<MarkupStatus, string> = {
  fail: "border-red-200 bg-red-50 text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200",
  needs_info:
    "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200",
  pass: "border-green-200 bg-green-50 text-green-800 dark:border-green-900 dark:bg-green-950 dark:text-green-200",
  not_applicable:
    "border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300",
  fact: "border-blue-200 bg-blue-50 text-blue-800 dark:border-blue-900 dark:bg-blue-950 dark:text-blue-200",
};

/** Tailwind classes for a finding / markup status (fail red, needs_info amber, pass green, ...). */
export function statusClass(status: MarkupStatus): string {
  return STATUS_CLASSES[status] ?? STATUS_CLASSES.not_applicable;
}

/** Coloured status pill, e.g. "Fail", "Needs info". Never says "approved" or "compliant". */
export function StatusBadge({ status, className }: { status: MarkupStatus; className?: string }) {
  return (
    <Badge variant="outline" className={cn(statusClass(status), className)} data-status={status}>
      {findingStatusLabel(status)}
    </Badge>
  );
}
