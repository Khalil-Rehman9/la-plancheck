"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { AddressForm } from "@/components/AddressForm";
import { ReportError } from "@/components/report/ReportError";
import { ReportSkeleton } from "@/components/report/ReportSkeleton";
import { ReportView } from "@/components/report/ReportView";
import { fetchFeasibility, type FeasibilityReport, type FeasibilityRequest } from "@/lib/api";

type State =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "error"; error: unknown }
  | { status: "ready"; report: FeasibilityReport };

/** Build the request from the query string; null when neither parameter is present. */
export function requestFromParams(params: URLSearchParams): FeasibilityRequest | null {
  const apn = params.get("apn")?.trim();
  if (apn) return { apn };
  const address = params.get("address")?.trim();
  if (address) return { address };
  return null;
}

export function ReportPageClient() {
  const searchParams = useSearchParams();
  const request = requestFromParams(searchParams);
  const requestKey = JSON.stringify(request);
  const [state, setState] = useState<State>({ status: request ? "loading" : "idle" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const req = JSON.parse(requestKey) as FeasibilityRequest | null;
    if (!req) {
      setState({ status: "idle" });
      return;
    }
    const controller = new AbortController();
    setState({ status: "loading" });
    fetchFeasibility(req, { signal: controller.signal })
      .then((report) => setState({ status: "ready", report }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setState({ status: "error", error });
      });
    return () => controller.abort();
  }, [requestKey, attempt]);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  const query = request?.apn ?? request?.address ?? "";

  if (state.status === "idle") {
    return (
      <div className="mx-auto max-w-2xl space-y-4 py-10">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Check a parcel</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Enter a street address in the City of Los Angeles, or an assessor parcel number.
          </p>
        </div>
        <AddressForm />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="print-hidden max-w-2xl">
        <AddressForm key={query} initialValue={query} compact />
      </div>
      {state.status === "loading" && <ReportSkeleton />}
      {state.status === "error" && <ReportError error={state.error} onRetry={retry} />}
      {state.status === "ready" && <ReportView report={state.report} />}
    </div>
  );
}
