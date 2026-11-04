"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "@/lib/utils";

const NAV = [
  { href: "/", label: "Parcel check", match: (p: string) => p === "/" || p.startsWith("/report") },
  { href: "/plancheck", label: "Plan check", match: (p: string) => p.startsWith("/plancheck") },
  { href: "/datasets", label: "Datasets", match: (p: string) => p.startsWith("/datasets") },
];

/** Compact site header: wordmark, three sections, nothing else. */
export function SiteHeader() {
  const pathname = usePathname() ?? "/";
  return (
    <header
      data-site-header
      className="print-hidden sticky top-0 z-40 border-b bg-background/90 backdrop-blur supports-[backdrop-filter]:bg-background/75"
    >
      <div className="mx-auto flex h-12 max-w-[1600px] items-center gap-6 px-4 sm:px-6">
        <Link href="/" className="flex items-center gap-2.5 text-[15px] font-semibold tracking-tight">
          <span
            aria-hidden="true"
            className="grid size-6 place-items-center rounded-md bg-foreground text-[10px] font-bold text-background"
          >
            LA
          </span>
          PlanCheck
        </Link>
        <nav aria-label="Primary" className="flex items-center gap-1 overflow-x-auto text-sm whitespace-nowrap">
          {NAV.map((item) => {
            const active = item.match(pathname);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "rounded-md px-2.5 py-1.5 transition-colors",
                  active
                    ? "bg-accent font-medium text-foreground"
                    : "text-muted-foreground hover:bg-accent/60 hover:text-foreground",
                )}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
        <span className="ml-auto hidden text-xs text-muted-foreground md:inline">
          City of Los Angeles · residential zoning
        </span>
      </div>
    </header>
  );
}
