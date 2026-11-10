import Link from "next/link";
import { AlertTriangle } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ApiError, apiBase } from "@/lib/api";

const TITLES: Record<string, string> = {
  parcel_not_found: "No parcel found",
  geocode_failed: "Address not found",
  outside_city_of_la: "Outside the City of Los Angeles",
  outside_fixture_coverage: "Not covered by the offline sample data",
  validation_error: "Invalid request",
  network_error: "API unreachable",
};

const HINTS: Record<string, string> = {
  parcel_not_found: "The geocoded point did not fall on an assessor parcel. Try the APN instead.",
  geocode_failed: "Add the city and ZIP, e.g. \"605 S Irving Blvd, Los Angeles, CA 90005\".",
  outside_city_of_la:
    "This tool covers the City of Los Angeles only; county areas and other cities use different codes.",
  outside_fixture_coverage:
    "The API is running on the offline fixtures, which only know the three sample sites. Run `make seed` to load the real GeoHub and County layers, then start the API with LAPC_DATA_MODE=postgis.",
  network_error: networkErrorHint(),
};

/**
 * A browser reports a CORS rejection as the same TypeError as a dead server, so the hint has to
 * name both causes. The CORS sentence only applies when the API is called cross-origin (an
 * absolute base URL); a relative `/api` base goes through the same-origin Next.js rewrite.
 */
export function networkErrorHint(): string {
  const base = apiBase();
  const start = `Start the API (make api) and check NEXT_PUBLIC_API_URL (currently ${base}).`;
  if (!/^https?:\/\//i.test(base)) return start;
  return (
    `${start} If the API is running, make sure LAPC_CORS_ORIGINS on the API includes this ` +
    "page's origin, or set NEXT_PUBLIC_API_URL=/api to use the same-origin proxy."
  );
}

interface ReportErrorProps {
  error: unknown;
  onRetry?: () => void;
}

/** Error state showing the API's error code and message. */
export function ReportError({ error, onRetry }: ReportErrorProps) {
  const apiError = error instanceof ApiError ? error : null;
  const code = apiError?.code ?? "unexpected_error";
  const message = apiError?.message ?? (error instanceof Error ? error.message : String(error));
  return (
    <Alert variant="destructive">
      <AlertTriangle aria-hidden="true" />
      <AlertTitle>{TITLES[code] ?? "Could not produce a report"}</AlertTitle>
      <AlertDescription>
        <p>{message}</p>
        {HINTS[code] && <p>{HINTS[code]}</p>}
        <p className="font-mono text-xs">
          code: {code}
          {apiError && apiError.status > 0 ? ` · HTTP ${apiError.status}` : ""}
        </p>
        <div className="mt-2 flex flex-wrap gap-2">
          {onRetry && (
            <Button type="button" size="sm" variant="outline" onClick={onRetry}>
              Try again
            </Button>
          )}
          <Button size="sm" variant="ghost" asChild>
            <Link href="/">Check another address</Link>
          </Button>
        </div>
      </AlertDescription>
    </Alert>
  );
}
