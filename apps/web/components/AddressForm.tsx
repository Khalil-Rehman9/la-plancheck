"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition, type FormEvent } from "react";
import { ArrowRight, Search } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { EXAMPLE_SITES } from "@/lib/examples";
import { normalizeApn } from "@/lib/zoning";

/** Build the `/report` URL for free text: APN-looking input becomes `?apn=`, anything else `?address=`. */
export function reportHref(query: string): string | null {
  const trimmed = query.trim();
  if (!trimmed) return null;
  const apn = normalizeApn(trimmed);
  const params = new URLSearchParams(apn ? { apn } : { address: trimmed });
  return `/report?${params.toString()}`;
}

interface AddressFormProps {
  initialValue?: string;
  /** Hide the example buttons (e.g. when embedded in the report page). */
  compact?: boolean;
}

/** Address / APN form; navigates to the report page. */
export function AddressForm({ initialValue = "", compact = false }: AddressFormProps) {
  const router = useRouter();
  const [value, setValue] = useState(initialValue);
  // useTransition resets `pending` when the navigation settles, including a push to the URL the
  // page already shows (which does not remount the form), so the controls never stay disabled.
  const [pending, startTransition] = useTransition();

  function go(query: string) {
    const href = reportHref(query);
    if (!href) return;
    startTransition(() => {
      router.push(href);
    });
  }

  function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    go(value);
  }

  return (
    <div className="w-full">
      <form onSubmit={onSubmit} className="flex flex-col gap-2 sm:flex-row" role="search">
        <label htmlFor="address" className="sr-only">
          Street address in the City of Los Angeles, or an APN
        </label>
        <div className="relative flex-1">
          <Search
            className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <Input
            id="address"
            name="address"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder="Street address in the City of Los Angeles, or an APN like 5503-016-001"
            autoComplete="street-address"
            className="h-11 pl-9 text-base"
            required
          />
        </div>
        <Button type="submit" size="lg" className="h-11" disabled={pending || !value.trim()}>
          Run pre-check
          <ArrowRight aria-hidden="true" />
        </Button>
      </form>
      {!compact && (
        <div className="mt-4">
          <p className="text-xs text-muted-foreground">Try an example</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {EXAMPLE_SITES.map((site) => (
              <Button
                key={site.id}
                type="button"
                variant="outline"
                size="sm"
                onClick={() => go(site.address)}
                title={site.hint}
                disabled={pending}
              >
                {site.name}
                <span className="hidden text-muted-foreground sm:inline">· {site.address}</span>
              </Button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
