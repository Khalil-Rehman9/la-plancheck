import { CheckCircle2, FileText, MapPinned, ShieldAlert } from "lucide-react";

import { AddressForm } from "@/components/AddressForm";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

const STEPS = [
  {
    icon: MapPinned,
    title: "Locate the parcel",
    text: "Geocode the address, find the assessor parcel and intersect it with the City zoning layer and overlays.",
  },
  {
    icon: CheckCircle2,
    title: "Apply the rules",
    text: "Deterministic rule packs compute the zoning envelope: height, setbacks, floor area, density, parking, ADU allowances. Every row cites the LAMC.",
  },
  {
    icon: ShieldAlert,
    title: "Surface the flags",
    text: "Hillside, fire, fault, liquefaction, HPOZ, specific plan, coastal zone and more, each with a plain-English explanation and what it changes.",
  },
  {
    icon: FileText,
    title: "Read the summary",
    text: "A short written summary explains the findings. It never decides anything: the rules do.",
  },
];

export default function HomePage() {
  return (
    <div className="mx-auto max-w-6xl px-4 py-10 sm:py-16">
      <section className="mx-auto max-w-3xl text-center">
        <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          City of Los Angeles · residential zoning
        </p>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight sm:text-5xl">
          Know what a lot allows before you draw.
        </h1>
        <p className="mt-4 text-base text-muted-foreground sm:text-lg">
          Enter an address or APN to get the zoning envelope, hazard and overlay flags, SB 9 and
          ADU notes, and a short written summary, with LAMC citations throughout.
        </p>
        <div className="mt-8 text-left">
          <AddressForm />
        </div>
      </section>

      <Alert className="mx-auto mt-10 max-w-3xl">
        <ShieldAlert aria-hidden="true" />
        <AlertTitle>Pre-check, not approval</AlertTitle>
        <AlertDescription>
          Results come from public GIS layers and published code rules and may be out of date or
          generalized. Verify with LADBS and Los Angeles City Planning (ZIMAS) before relying on
          them.
        </AlertDescription>
      </Alert>

      <section className="mt-14 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
        {STEPS.map((step) => (
          <div key={step.title} className="rounded-lg border p-5">
            <step.icon className="size-5 text-muted-foreground" aria-hidden="true" />
            <h2 className="mt-3 text-sm font-semibold">{step.title}</h2>
            <p className="mt-1 text-sm text-muted-foreground">{step.text}</p>
          </div>
        ))}
      </section>
    </div>
  );
}
