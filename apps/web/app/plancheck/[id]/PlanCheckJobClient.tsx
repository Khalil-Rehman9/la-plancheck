"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { AlertTriangle, Clock } from "lucide-react";

import { JobProgress } from "@/components/plancheck/JobProgress";
import { PlanCheckReportView } from "@/components/plancheck/PlanCheckReportView";
import { DisclaimerBanner, NoticeBar } from "@/components/report/DisclaimerBanner";
import { networkErrorHint } from "@/components/report/ReportError";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { absoluteApiUrl, ApiError, apiErrorTitle, fetchJob, jobReportJsonUrl } from "@/lib/api";
import { authHeaders } from "@/lib/auth";
import { PLANCHECK_DISCLAIMER, type JobStatus, type PlanCheckReport } from "@/lib/plancheck";
import { initialState, isTerminal, reduce, type PollEvent, type PollState } from "@/lib/polling";

const FATAL_CODES = new Set(["job_not_found", "job_forbidden", "unauthorized"]);

const JOB_ERROR_HINTS: Record<string, string> = {
  parcel_not_found: "The geocoded point did not fall on an assessor parcel. Try the APN instead.",
  geocode_failed: 'Add the city and ZIP, e.g. "605 S Irving Blvd, Los Angeles, CA 90005".',
  outside_city_of_la:
    "This tool covers the City of Los Angeles only; county areas and other cities use different codes.",
  outside_fixture_coverage:
    "The API is running on the offline fixtures, which only know the three sample sites. Run `make seed` to load the real GeoHub and County layers, then start the API with LAPC_DATA_MODE=postgis.",
  extraction_failed:
    "The drawing set could not be read. Vector PDFs exported from CAD work best; scanned sets need the vision backend.",
  internal_error: "Something went wrong in the pipeline. The job id below helps when reporting it.",
};

type ClientEvent = PollEvent | { type: "reset"; now: number };

/** `lib/polling.reduce` plus a `reset` that starts a fresh poll (after a timeout). */
function pollReducer(state: PollState, event: ClientEvent): PollState {
  if (event.type === "reset") return initialState(event.now);
  return reduce(state, event);
}

/** Polls the job, shows progress, then the report. The notice is present in every state. */
export function PlanCheckJobClient() {
  const params = useParams<{ id: string }>();
  const jobId = params.id;
  const [state, dispatch] = useReducer(pollReducer, undefined, () => initialState(Date.now()));
  const [report, setReport] = useState<PlanCheckReport | null>(null);
  const [reportError, setReportError] = useState<string | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Restart polling from scratch (after a timeout or a report-load error).
  const restart = useCallback(() => {
    setReport(null);
    setReportError(null);
    dispatch({ type: "reset", now: Date.now() });
  }, []);

  // Drive the state machine: fetch when "fetching", arm a timer when "waiting".
  useEffect(() => {
    if (state.phase === "fetching") {
      const controller = new AbortController();
      fetchJob(jobId, { signal: controller.signal })
        .then((job) => dispatch({ type: "response", job, now: Date.now() }))
        .catch((err: unknown) => {
          if (controller.signal.aborted) return;
          const apiError = err instanceof ApiError ? err : null;
          dispatch({
            type: "error",
            message: apiError ? `${apiError.code}: ${apiError.message}` : String(err),
            fatal: apiError ? FATAL_CODES.has(apiError.code) : false,
            now: Date.now(),
          });
        });
      return () => controller.abort();
    }
    if (state.phase === "waiting" && state.delayMs !== null) {
      timerRef.current = setTimeout(() => dispatch({ type: "tick", now: Date.now() }), state.delayMs);
      return () => {
        if (timerRef.current) clearTimeout(timerRef.current);
      };
    }
    return undefined;
  }, [state.phase, state.delayMs, state.attempt, jobId]);

  // Pause while the tab is hidden.
  useEffect(() => {
    const onVisibility = () =>
      dispatch({ type: document.hidden ? "hidden" : "visible", now: Date.now() });
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, []);

  // When done, use the embedded report; fall back to report.json if the status omitted it.
  const doneJob: JobStatus | null = state.phase === "done" ? state.job : null;
  useEffect(() => {
    if (!doneJob) return;
    if (doneJob.report) {
      setReport(doneJob.report);
      return;
    }
    const controller = new AbortController();
    authHeaders()
      .then((headers) =>
        fetch(absoluteApiUrl(jobReportJsonUrl(doneJob.job_id)), {
          headers,
          cache: "no-store",
          signal: controller.signal,
        }),
      )
      .then(async (res) => {
        if (!res.ok) throw new Error(`report.json returned HTTP ${res.status}`);
        setReport((await res.json()) as PlanCheckReport);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setReportError(err instanceof Error ? err.message : String(err));
      });
    return () => controller.abort();
  }, [doneJob]);

  const job = state.job;
  const terminal = isTerminal(state.phase);

  if (report) return <PlanCheckReportView report={report} />;

  return (
    <div className="space-y-6">
      <NoticeBar text={PLANCHECK_DISCLAIMER} />

      {!terminal && (
        <JobProgress
          job={job}
          note={
            state.phase === "paused"
              ? "Polling is paused while this tab is hidden."
              : state.error
                ? `Last status request failed (${state.error}); retrying.`
                : null
          }
        />
      )}

      {state.phase === "failed" && <FailedCard job={job} error={state.error} jobId={jobId} />}

      {state.phase === "timed_out" && (
        <Alert data-job-timed-out className="mx-auto max-w-xl">
          <Clock aria-hidden="true" />
          <AlertTitle>Still running after 10 minutes</AlertTitle>
          <AlertDescription>
            <p>
              The job has not finished yet. Large or scanned sets take longer; you can keep waiting
              or come back to this page later. The job keeps running on the server.
            </p>
            <p className="font-mono text-xs">
              job {jobId}
              {job && ` · last step ${job.progress.step} (${job.progress.pct}%)`}
            </p>
            <div className="mt-2 flex gap-2">
              <Button type="button" size="sm" variant="outline" onClick={restart}>
                Keep waiting
              </Button>
              <Button size="sm" variant="ghost" asChild>
                <Link href="/plancheck">Check another set</Link>
              </Button>
            </div>
          </AlertDescription>
        </Alert>
      )}

      {state.phase === "done" && !reportError && <JobProgress job={job} note="Loading the report." />}
      {reportError && (
        <Alert variant="destructive" className="mx-auto max-w-xl">
          <AlertTriangle aria-hidden="true" />
          <AlertTitle>Report not loaded</AlertTitle>
          <AlertDescription>
            <p>{reportError}</p>
            <Button type="button" size="sm" variant="outline" onClick={restart}>
              Try again
            </Button>
          </AlertDescription>
        </Alert>
      )}

      <DisclaimerBanner text={PLANCHECK_DISCLAIMER} className="mx-auto max-w-xl" />
    </div>
  );
}

function FailedCard({
  job,
  error,
  jobId,
}: {
  job: JobStatus | null;
  error: string | null;
  jobId: string;
}) {
  const code = job?.error?.code ?? error?.split(":")[0] ?? "internal_error";
  const message = job?.error?.message ?? error ?? "The job failed.";
  const title = apiErrorTitle(code);
  const hint = JOB_ERROR_HINTS[code] ?? (code === "network_error" ? networkErrorHint() : null);
  return (
    <Alert variant="destructive" data-job-error={code} className="mx-auto max-w-xl">
      <AlertTriangle aria-hidden="true" />
      <AlertTitle>{title === "Request failed" ? "Plan check failed" : title}</AlertTitle>
      <AlertDescription>
        <p>{message}</p>
        {hint && <p>{hint}</p>}
        <p className="font-mono text-xs">
          code: {code} · job {jobId}
          {job?.input.filename && ` · ${job.input.filename}`}
        </p>
        <div className="mt-2 flex flex-wrap gap-2">
          <Button size="sm" variant="outline" asChild>
            <Link href="/plancheck">Upload another set</Link>
          </Button>
          {job?.input.address && (
            <Button size="sm" variant="ghost" asChild>
              <Link href={`/report?address=${encodeURIComponent(job.input.address)}`}>
                Site feasibility only
              </Link>
            </Button>
          )}
        </div>
      </AlertDescription>
    </Alert>
  );
}
