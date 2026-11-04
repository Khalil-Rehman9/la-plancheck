import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { ReportLocation, ReportParcel } from "@/lib/api";
import { formatFeet, formatSqft } from "@/lib/zoning";

interface ParcelCardProps {
  parcel: ReportParcel;
  location: ReportLocation;
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 py-1.5 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="text-right font-medium">{children}</dd>
    </div>
  );
}

/** Parcel identity and size: APN, situs address, lot area and dimensions. */
export function ParcelCard({ parcel, location }: ParcelCardProps) {
  const hasDims = parcel.lot_width_ft !== null || parcel.lot_depth_ft !== null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Parcel</CardTitle>
        <CardDescription>{parcel.situs_address ?? location.matched_address ?? "—"}</CardDescription>
      </CardHeader>
      <CardContent>
        <dl className="divide-y">
          <Row label="APN">
            <span className="font-mono">{parcel.apn}</span>
          </Row>
          {parcel.ain && (
            <Row label="AIN">
              <span className="font-mono">{parcel.ain}</span>
            </Row>
          )}
          <Row label="Lot area">
            <span className="inline-flex flex-wrap items-center justify-end gap-1.5">
              {formatSqft(parcel.lot_area_sqft)}
              <Badge variant="secondary" className="font-normal">
                {parcel.lot_area_source === "assessor" ? "assessor" : "from geometry"}
              </Badge>
            </span>
          </Row>
          <Row label="Dimensions">
            {hasDims ? (
              <>
                {formatFeet(parcel.lot_width_ft)} × {formatFeet(parcel.lot_depth_ft)}
                <span className="block text-xs font-normal text-muted-foreground">
                  {parcel.dimensions_source === "min_rotated_rectangle"
                    ? "approx. width × depth of the parcel outline (shorter side first), not measured frontage"
                    : "width × depth"}
                </span>
              </>
            ) : (
              <span className="text-muted-foreground">not derivable</span>
            )}
          </Row>
          {(parcel.use_type || parcel.use_description) && (
            <Row label="Assessor use">
              {[parcel.use_type, parcel.use_description].filter(Boolean).join(" · ")}
            </Row>
          )}
          <Row label="Location">
            <span className="font-mono text-xs">
              {location.lat.toFixed(5)}, {location.lon.toFixed(5)}
            </span>
            <span className="block text-xs font-normal text-muted-foreground">
              via {location.geocoder}
            </span>
          </Row>
        </dl>
      </CardContent>
    </Card>
  );
}
