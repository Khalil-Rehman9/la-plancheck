import type { ReportFlag, ReportLocation, ReportParcel } from "@/lib/api";
import { flagDetail } from "@/lib/report-summary";
import { formatFeet, formatSqft } from "@/lib/zoning";

interface ParcelCardProps {
  parcel: ReportParcel;
  location: ReportLocation;
  /** Context flags (community plan, council district) are shown as parcel facts when present. */
  flags?: ReportFlag[];
}

function Row({
  label,
  children,
  note,
}: {
  label: string;
  children: React.ReactNode;
  note?: string | null;
}) {
  return (
    <div className="py-2.5 first:pt-0 last:pb-0">
      <div className="flex items-baseline justify-between gap-4 text-sm">
        <dt className="shrink-0 text-muted-foreground">{label}</dt>
        <dd className="tnum min-w-0 text-right font-medium">{children}</dd>
      </div>
      {note && <p className="mt-0.5 text-right text-xs leading-4 text-muted-foreground">{note}</p>}
    </div>
  );
}

/** Parcel identity and size: address, APN, lot area, dimensions, use, community plan, council district. */
export function ParcelCard({ parcel, location, flags = [] }: ParcelCardProps) {
  const hasDims = parcel.lot_width_ft !== null || parcel.lot_depth_ft !== null;
  const plan = flags.find((f) => f.key === "community_plan_area" && f.status === "yes");
  const district = flags.find((f) => f.key === "council_district" && f.status === "yes");
  const planName = plan ? flagDetail(plan) : null;
  const districtName = district ? flagDetail(district) : null;
  const use = [parcel.use_type, parcel.use_description].filter(Boolean).join(" · ");
  return (
    <div className="rounded-xl border bg-card p-5" data-parcel={parcel.apn}>
      <h2 className="text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">Parcel</h2>
      <dl className="mt-3 divide-y">
        <Row label="APN">{parcel.apn}</Row>
        <Row
          label="Lot area"
          note={parcel.lot_area_source === "assessor" ? "Assessor record" : "Measured from the outline"}
        >
          {formatSqft(parcel.lot_area_sqft)}
        </Row>
        <Row
          label="Dimensions"
          note={
            hasDims && parcel.dimensions_source === "min_rotated_rectangle"
              ? "Approximate, from the parcel outline; not measured frontage"
              : null
          }
        >
          {hasDims ? (
            <>
              {formatFeet(parcel.lot_width_ft)} × {formatFeet(parcel.lot_depth_ft)}
            </>
          ) : (
            <span className="font-normal text-muted-foreground">not derivable</span>
          )}
        </Row>
        {use && <Row label="Assessor use">{use}</Row>}
        {planName && <Row label="Community plan">{planName}</Row>}
        {districtName && (
          <Row label="Council district">
            {/^\d+$/.test(districtName) ? `CD ${districtName}` : districtName}
          </Row>
        )}
        <Row label="Location" note={`Geocoded by ${location.geocoder}`}>
          <span className="font-normal text-muted-foreground">
            {location.lat.toFixed(5)}, {location.lon.toFixed(5)}
          </span>
        </Row>
      </dl>
    </div>
  );
}
