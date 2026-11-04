"use client";

import { useCallback, useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";

import { ReportError } from "@/components/report/ReportError";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { fetchDatasets, type DatasetEntry } from "@/lib/api";

type State =
  | { status: "loading" }
  | { status: "error"; error: unknown }
  | { status: "ready"; datasets: DatasetEntry[] };

export function DatasetsClient() {
  const [state, setState] = useState<State>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading" });
    fetchDatasets({ signal: controller.signal })
      .then((datasets) => setState({ status: "ready", datasets }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setState({ status: "error", error });
      });
    return () => controller.abort();
  }, [attempt]);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  if (state.status === "loading") {
    return (
      <div className="space-y-2" aria-busy="true">
        {Array.from({ length: 8 }, (_, i) => (
          <Skeleton key={i} className="h-10 w-full" />
        ))}
      </div>
    );
  }
  if (state.status === "error") {
    return <ReportError error={state.error} onRetry={retry} />;
  }

  return (
    <div className="overflow-x-auto rounded-lg border">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Dataset</TableHead>
            <TableHead>Role</TableHead>
            <TableHead>Flag</TableHead>
            <TableHead>Publisher</TableHead>
            <TableHead>Licence</TableHead>
            <TableHead>Refresh</TableHead>
            <TableHead>Links</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {state.datasets.map((d) => (
            <TableRow key={d.key}>
              <TableCell className="align-top">
                <div className="font-medium">{d.title}</div>
                <div className="font-mono text-xs text-muted-foreground">{d.key}</div>
                {d.notes && (
                  <p className="mt-1 max-w-md text-xs whitespace-normal text-muted-foreground">
                    {d.notes}
                  </p>
                )}
              </TableCell>
              <TableCell className="align-top">
                <Badge variant="secondary">{d.role}</Badge>
              </TableCell>
              <TableCell className="align-top font-mono text-xs">{d.flag_key ?? "—"}</TableCell>
              <TableCell className="max-w-48 align-top text-xs whitespace-normal">
                {d.publisher ?? "—"}
              </TableCell>
              <TableCell className="max-w-48 align-top text-xs whitespace-normal">
                {d.license ?? "—"}
                {d.redistribution && (
                  <Badge variant="outline" className="mt-1 block w-fit font-normal">
                    {d.redistribution}
                  </Badge>
                )}
              </TableCell>
              <TableCell className="align-top text-xs">{d.refresh ?? "—"}</TableCell>
              <TableCell className="align-top text-xs">
                <div className="flex flex-col gap-1">
                  {d.portal_url && (
                    <a
                      href={d.portal_url}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="inline-flex items-center gap-1 underline underline-offset-4"
                    >
                      portal <ExternalLink className="size-3" aria-hidden="true" />
                    </a>
                  )}
                  {d.service_url && (
                    <a
                      href={d.service_url}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="inline-flex items-center gap-1 underline underline-offset-4"
                    >
                      service{" "}
                      {d.service_url_verified ? (
                        <Badge variant="secondary" className="font-normal">
                          verified
                        </Badge>
                      ) : (
                        <Badge variant="outline" className="font-normal">
                          unverified
                        </Badge>
                      )}
                    </a>
                  )}
                </div>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
