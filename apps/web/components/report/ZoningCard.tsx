import { Split } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { ReportZoning } from "@/lib/api";
import { formatFraction, formatZone, type ZoneChip } from "@/lib/zoning";
import { cn } from "@/lib/utils";

const CHIP_CLASSES: Record<ZoneChip["kind"], string> = {
  class: "bg-primary text-primary-foreground border-transparent text-sm px-2.5 py-1",
  height: "bg-secondary text-secondary-foreground border-transparent",
  qualifier:
    "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200",
  overlay: "border-border text-foreground",
};

function ZoneChips({ chips }: { chips: ZoneChip[] }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {chips.map((chip, i) => (
        <Tooltip key={`${chip.kind}-${chip.text}-${i}`}>
          <TooltipTrigger asChild>
            {/* tabIndex makes the tooltip (the only place `chip.title` appears) keyboard-reachable. */}
            <Badge
              variant="outline"
              tabIndex={0}
              className={cn("rounded-md", CHIP_CLASSES[chip.kind])}
            >
              {chip.text}
            </Badge>
          </TooltipTrigger>
          <TooltipContent>{chip.title}</TooltipContent>
        </Tooltip>
      ))}
    </div>
  );
}

/** Zone string parsed into chips (qualifiers, class, height district, overlays) plus split-zoning notice. */
export function ZoningCard({ zoning }: { zoning: ReportZoning }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          Zoning
          <span className="font-mono text-base font-normal text-muted-foreground">
            {zoning.zone_string}
          </span>
        </CardTitle>
        {zoning.zone_description && <CardDescription>{zoning.zone_description}</CardDescription>}
      </CardHeader>
      <CardContent className="space-y-4">
        <ZoneChips chips={formatZone(zoning)} />
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-4">
          <dt className="text-muted-foreground">Zone class</dt>
          <dd className="font-medium">{zoning.zone_class}</dd>
          <dt className="text-muted-foreground">Family</dt>
          <dd className="font-medium">{zoning.zone_family}</dd>
          <dt className="text-muted-foreground">Height district</dt>
          <dd className="font-medium">{zoning.height_district ?? "—"}</dd>
          <dt className="text-muted-foreground">Residential</dt>
          <dd className="font-medium">{zoning.is_residential ? "yes" : "no"}</dd>
        </dl>
        {zoning.split_zoning && (
          <Alert>
            <Split aria-hidden="true" />
            <AlertTitle>Split zoning</AlertTitle>
            <AlertDescription>
              <p>
                This parcel intersects more than one zoning polygon. The envelope below uses the
                largest share; each part of the lot is governed by its own zone (LAMC 12.23 /
                12.24, verify on ZIMAS).
              </p>
              <ul className="mt-1 w-full space-y-1">
                {zoning.zones.map((z) => (
                  <li key={z.zone_string} className="flex items-center justify-between gap-3">
                    <ZoneChips chips={formatZone(z.zone_string)} />
                    <span className="font-mono text-xs">{formatFraction(z.area_fraction)}</span>
                  </li>
                ))}
              </ul>
            </AlertDescription>
          </Alert>
        )}
      </CardContent>
    </Card>
  );
}
