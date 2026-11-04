import { Check, Loader2 } from "lucide-react";

import { formatBytes, JOB_STEP_LABELS, type JobStatus, type JobStep } from "@/lib/plancheck";
import { cn } from "@/lib/utils";

interface JobProgressProps {
  job: JobStatus | null;
  /** Shown under the steps while no response has arrived yet or between polls. */
  note?: string | null;
}

const STEPS: JobStep[] = [
  "ingest",
  "classify",
  "extract",
  "feasibility",
  "checks",
  "markups",
  "summary",
  "render",
];

/** Pipeline steps for a queued / running job, with the current step marked. */
export function JobProgress({ job, note }: JobProgressProps) {
  const pct = job ? Math.max(0, Math.min(100, Math.round(job.progress.pct))) : 0;
  const current = job?.progress.step ?? "queued";
  const currentIndex = STEPS.indexOf(current as JobStep);
  return (
    <div
      className="mx-auto max-w-xl rounded-xl border bg-card p-6"
      data-job-progress={job?.status ?? "connecting"}
    >
      <div className="flex items-start gap-3">
        <Loader2 className="mt-0.5 size-5 shrink-0 animate-spin text-primary" aria-hidden="true" />
        <div className="min-w-0">
          <h1 className="text-lg font-semibold tracking-tight">Checking the drawing set</h1>
          <p className="mt-0.5 truncate text-sm text-muted-foreground">
            {job
              ? `${job.input.filename} · ${formatBytes(job.input.size_bytes)} · ${job.input.address ?? job.input.apn ?? ""}`
              : "Contacting the API."}
          </p>
        </div>
        <span className="tnum ml-auto shrink-0 text-sm font-medium text-muted-foreground">{pct}%</span>
      </div>

      <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-full rounded-full bg-primary transition-[width] duration-500" style={{ width: `${pct}%` }} />
      </div>

      <ol className="mt-5 grid gap-x-6 gap-y-2 sm:grid-cols-2">
        {STEPS.map((step, i) => {
          const done = currentIndex > i || current === "done";
          const active = step === current;
          return (
            <li
              key={step}
              className={cn(
                "flex items-center gap-2.5 text-sm",
                done ? "text-muted-foreground" : active ? "font-medium text-foreground" : "text-muted-foreground/60",
              )}
              data-job-step={active ? step : undefined}
              aria-current={active ? "step" : undefined}
            >
              <span
                className={cn(
                  "grid size-5 shrink-0 place-items-center rounded-full border text-[10px]",
                  done && "border-pass bg-pass text-background",
                  active && "border-primary text-primary",
                )}
              >
                {done ? <Check className="size-3" aria-hidden="true" /> : active ? <Loader2 className="size-3 animate-spin" aria-hidden="true" /> : i + 1}
              </span>
              {JOB_STEP_LABELS[step]}
            </li>
          );
        })}
      </ol>

      {(job?.progress.message || note) && (
        <p className="mt-4 text-xs text-muted-foreground">{job?.progress.message ?? note}</p>
      )}
      <p className="mt-4 border-t pt-3 text-xs text-muted-foreground">
        Facts are read from the drawings by software, then deterministic zoning rules decide each
        finding. Nothing here is an approval.
      </p>
    </div>
  );
}
