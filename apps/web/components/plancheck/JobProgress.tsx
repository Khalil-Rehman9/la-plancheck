import { Loader2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { formatBytes, JOB_STEP_LABELS, type JobStatus } from "@/lib/plancheck";

interface JobProgressProps {
  job: JobStatus | null;
  /** Shown under the bar while no response has arrived yet or between polls. */
  note?: string | null;
}

/** Progress bar with the pipeline step label for a queued / running job. */
export function JobProgress({ job, note }: JobProgressProps) {
  const pct = job ? Math.max(0, Math.min(100, Math.round(job.progress.pct))) : 0;
  const step = job ? JOB_STEP_LABELS[job.progress.step] ?? job.progress.step : "Contacting the API";
  return (
    <Card data-job-progress={job?.status ?? "connecting"}>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2">
          <Loader2 className="size-4 animate-spin" aria-hidden="true" />
          Checking the drawing set
          {job && (
            <Badge variant="secondary" className="font-mono font-normal">
              {job.status}
            </Badge>
          )}
        </CardTitle>
        <CardDescription>
          {job
            ? `${job.input.filename} (${formatBytes(job.input.size_bytes)}) · ${
                job.input.address ?? job.input.apn ?? ""
              }`
            : "Waiting for the first status update."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <Progress value={pct} aria-label={`${pct}% ${step}`} />
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
          <span data-job-step={job?.progress.step ?? ""}>{step}</span>
          <span className="font-mono text-xs text-muted-foreground">{pct}%</span>
        </div>
        {job?.progress.message && (
          <p className="text-xs text-muted-foreground">{job.progress.message}</p>
        )}
        {note && <p className="text-xs text-muted-foreground">{note}</p>}
        <p className="text-xs text-muted-foreground">
          Facts are read from the drawings by software, then deterministic zoning rules decide
          each finding. Nothing here is an approval.
        </p>
      </CardContent>
    </Card>
  );
}
